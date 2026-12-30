import '../models/farm.dart';
import '../services/planting_cycle.dart';
import 'seasonal_fit.dart';
import 'decision_evidence_utils.dart';

Map<String, double> localMix(List<Plot> plots) {
  final areas = <String, double>{};
  for (final plot in plots) {
    final a = plot.planningAcres;
    if (!plot.farmerConfirmed ||
        plot.cropSowed != true ||
        a == null ||
        !a.isFinite ||
        a <= 0 ||
        plot.currentCrop?.trim().isNotEmpty != true) {
      continue;
    }
    final id = canonicalCrop(plot.currentCrop!);
    final key = seasonalProfiles.containsKey(id) ? id : 'other';
    areas[key] = (areas[key] ?? 0) + a;
  }
  final total = areas.values.fold<double>(0, (a, b) => a + b);
  return areas.map((k, v) => MapEntry(k, v / total));
}

Set<String>? commonCrops(Map status, String today) {
  final m = status['planting'];
  if (m is! Map ||
      today.length < 7 ||
      status['plot_state'] is! String ||
      (status['plot_state'] as String).trim().isEmpty ||
      status['plot_district'] is! String ||
      (status['plot_district'] as String).trim().isEmpty ||
      m['month'] != today.substring(0, 7) ||
      m['district'] != status['plot_district'] ||
      m['state'] != status['plot_state'] ||
      m['concentrated'] is! List) {
    return null;
  }
  return (m['concentrated'] as List).whereType<String>().toSet();
}

num stress(Map row) {
  final net = row['expected_net_profit_inr'] as num;
  final cost = row['total_cultivation_cost_inr'] as num;
  return net - 0.1 * (net + cost);
}

// Call only with financially verified rows for the same plot. Compare the
// same downside scenario across all rows, even on older API responses.
List<String> rankedReturns(Map<String, Map> rows, Object? preference,
    {Set<String>? common}) {
  num net(String id) => rows[id]!['expected_net_profit_inr'] as num;
  final ids = rows.keys.where((id) => net(id) > 0).toList();
  final modeled = ids.every((id) {
    final low = rows[id]!['conservative_return_inr'];
    return low is num && low.isFinite && low <= net(id);
  });
  num downside(String id) =>
      modeled ? rows[id]!['conservative_return_inr'] as num : stress(rows[id]!);
  final order = {for (var i = 0; i < ids.length; i++) ids[i]: i};
  ids.sort((a, b) {
    if (preference == 'CONSERVATIVE') {
      final safer = downside(b).compareTo(downside(a));
      if (safer != 0) return safer;
    } else if (preference == 'BALANCED') {
      final safeA = downside(a) >= 0, safeB = downside(b) >= 0;
      if (safeA != safeB) return safeA ? -1 : 1;
    }
    final more = net(b).compareTo(net(a));
    if (more != 0) return more;
    // Never invent a price penalty from a participation count. For an
    // economic tie prefer the crop with lower investment, then less crowding.
    final cost = (rows[a]!['total_cultivation_cost_inr'] as num)
        .compareTo(rows[b]!['total_cultivation_cost_inr'] as num);
    if (cost != 0) return cost;
    if (common != null) {
      final busyA = common.contains(canonicalCrop(a)),
          busyB = common.contains(canonicalCrop(b));
      if (busyA != busyB) return busyA ? 1 : -1;
    }
    return order[a]!.compareTo(order[b]!);
  });
  return ids;
}

// Gross revenue = forecast price * saleable quantity. Round the required
// price up to the next paisa, keeping forecast yield and costs fixed.
String? breakEvenPrice(Map row) {
  final price = row['expected_price_inr_per_tonne'];
  final cost = row['total_cultivation_cost_inr'];
  final net = row['expected_net_profit_inr'];
  if (price is! num ||
      !price.isFinite ||
      price <= 0 ||
      cost is! num ||
      !cost.isFinite ||
      cost <= 0 ||
      net is! num ||
      !net.isFinite ||
      net <= 0) {
    return null;
  }
  final paise = (price / 10) * (cost / (net + cost));
  if (!paise.isFinite || paise <= 0) return null;
  return (paise.ceil() / 100).toStringAsFixed(2);
}

/// Reprice the same saleable quantity used by the verified financial model.
/// This includes the model's existing selling costs exactly once.
({double kg, double cost})? projectedSale(Map? row) {
  if (row == null ||
      !isVerifiedFinancialScenario(row) ||
      breakEvenPrice(row) == null) {
    return null;
  }
  final cost = (row['total_cultivation_cost_inr'] as num).toDouble();
  final gross = (row['expected_net_profit_inr'] as num) + cost;
  final kg = gross * 1000 / (row['expected_price_inr_per_tonne'] as num);
  if (!kg.isFinite || kg < 1) return null;
  return (kg: kg, cost: cost);
}

String? projectedOffer(({double kg, double cost}) sale, double price, bool ml) {
  if (!price.isFinite || price <= 0 || price > 100000) return null;
  final sales = sale.kg * price;
  if (!sales.isFinite) return null;
  final net = (sales - sale.cost).round();
  final result = net < 0
      ? (ml ? '₹${-net} നഷ്ടം' : '₹${-net} loss')
      : (ml ? '₹$net മിച്ചം' : '₹$net left');
  final rate = price.toStringAsFixed(2);
  return ml
      ? 'കിലോയ്ക്ക് ₹$rate നിരക്കിൽ ഏകദേശം ${sale.kg.round()} കിലോ വിറ്റാൽ ₹${sales.round()}. പ്രതീക്ഷിക്കുന്ന ചെലവ് ₹${sale.cost.round()} കഴിഞ്ഞാൽ $result.'
      : 'At ₹$rate/kg for about ${sale.kg.round()} kg, sales would be ₹${sales.round()}. After estimated costs of ₹${sale.cost.round()}, $result.';
}

/// A price-only sensitivity test for a single harvest. Never applied to MSP,
/// historical district output, or an unpriced seasonal suggestion.
String? harvestSummary(Map row, bool ml) {
  if (!isVerifiedFinancialScenario(row)) return null;
  final net = row['expected_net_profit_inr'] as num;
  final cost = row['total_cultivation_cost_inr'] as num;
  final sales = cost + net;
  if (!sales.isFinite || sales < 0) return null;
  final days = row['crop_duration_days'];
  final duration =
      days is int && days > 0 ? (ml ? ' • $days ദിവസം' : ' • $days days') : '';
  final total = net < 0
      ? (ml ? '₹${net.abs().ceil()} നഷ്ടം' : '₹${net.abs().ceil()} loss')
      : (ml ? '₹${net.floor()} മിച്ചം' : '₹${net.floor()} left');
  return ml
      ? 'ഏകദേശ വിൽപ്പന ₹${sales.round()}. ചെലവ് ₹${cost.round()}. $total$duration'
      : 'Estimated sales ₹${sales.round()}. Costs ₹${cost.round()}. $total$duration';
}

String? downsideSummary(Map row, bool ml) {
  if (!isVerifiedFinancialScenario(row)) return null;
  final net = row['expected_net_profit_inr'] as num;
  final lower = row['conservative_return_inr'];
  final modeled = lower is num && lower.isFinite && lower <= net;
  final amount = modeled ? lower : stress(row);
  if (!amount.isFinite) return null;
  final result = amount < 0
      ? (ml ? '₹${amount.abs().ceil()} നഷ്ടം' : '₹${amount.abs().ceil()} loss')
      : (ml ? '₹${amount.floor()} മിച്ചം' : '₹${amount.floor()} left');
  if (modeled) {
    return ml ? 'കുറഞ്ഞ കണക്കിൽ $result' : 'Downside estimate • $result';
  }
  return ml
      ? 'വിളവ് മാറാതെ വില 10% കുറഞ്ഞാൽ $result'
      : 'If price falls 10% at the same yield • $result';
}

String planText(List<String> ids, Map<String, String> names,
    Map<String, Map> rows, Set<String>? common, bool ml) {
  String t(String a, String b) => ml ? b : a;
  final first = ids.first;
  final main = names[first];
  final busy = common?.contains(canonicalCrop(first)) == true;
  final alternate = ids
      .skip(1)
      .where((id) => !busy || !common!.contains(canonicalCrop(id)))
      .firstOrNull;
  final days = rows.isEmpty ? seasonalProfiles[alternate]?.days : null;
  String scenario(String id) {
    final row = rows[id]!;
    final net = (row['expected_net_profit_inr'] as num).round();
    final cost = (row['total_cultivation_cost_inr'] as num).round();
    final down = stress(row).round();
    final floor = breakEvenPrice(row);
    final low = row['conservative_return_inr'];
    return [
      t('${names[id]} costs about $cost rupees. Estimated net $net rupees.',
          '${names[id]} ചെലവ് ഏകദേശം $cost രൂപ. മിച്ചം $net രൂപ.'),
      if (low is num && low.isFinite && low <= net)
        t('Conservative estimate ${low.round()} rupees.',
            'കുറഞ്ഞ കണക്കിൽ ${low.round()} രൂപ.')
      else
        t('If price falls 10% with the same yield, net $down rupees.',
            'വിളവ് മാറാതെ വില പത്തു ശതമാനം കുറഞ്ഞാൽ മിച്ചം $down രൂപ.'),
      if (floor != null)
        t('At the expected yield, costs are covered at $floor rupees per kilo.',
            'പ്രതീക്ഷിച്ച വിളവ് കിട്ടിയാൽ കിലോയ്ക്ക് $floor രൂപ ലഭിച്ചാൽ ചെലവ് കിട്ടും.')
    ].join(' ');
  }

  return [
    if (rows.isNotEmpty)
      t('Estimates for one harvest.', 'ഒരു വിളവെടുപ്പിലെ ഏകദേശ കണക്ക്.'),
    if (rows.isNotEmpty) scenario(first),
    if (busy)
      t('$main accounts for at least 40% of planted area on average across 20 or more reporting farms in this district this month. Check buyer demand before expanding.',
          '$main ഈ മാസം ജില്ലയിൽ വിവരം നൽകിയ കുറഞ്ഞത് 20 കൃഷിയിടങ്ങളിൽ ശരാശരി 40 ശതമാനമെങ്കിലും സ്ഥലത്തുണ്ട്. കൂടുതൽ നടും മുമ്പ് വാങ്ങുന്നവരോട് ചോദിക്കൂ.'),
    if (common == null)
      t('District planting data insufficient.', 'ജില്ലയിലെ നടീൽ വിവരം പോരാ.'),
    if (alternate != null) ...[
      t('Alternative for this field: ${names[alternate]}.',
          'പകരം പരിഗണിക്കാം, ${names[alternate]}.'),
      if (days != null)
        t('Harvest in about $days days.',
            'ഏകദേശം $days ദിവസം കൊണ്ട് വിളവെടുക്കാം.'),
      if (rows.isNotEmpty) scenario(alternate),
      t('For a side crop, check ${names[alternate]} on a separate plot. Confirm its water, space and buyer first. These estimates cannot be added together.',
          'ഉപവിളയായി ${names[alternate]} മറ്റൊരു സ്ഥലത്ത് സാധ്യമാണോ നോക്കൂ. വെള്ളം, സ്ഥലം, വാങ്ങുന്നവർ എന്നിവ ഉറപ്പാക്കൂ. രണ്ട് കണക്കും കൂട്ടരുത്.')
    ] else if (busy)
      t('No less common option passed these checks.',
          'ഈ പരിശോധനയിൽ മറ്റൊരു അപൂർവ വിള കണ്ടെത്തിയില്ല.')
    else if (rows.isEmpty)
      t('No second crop passed the field checks. Check soil and irrigation with the local farm office before choosing a side crop.',
          'രണ്ടാമത്തെ വിള നിർദേശിക്കാൻ വിവരങ്ങൾ പോരാ. ഉപവിള തിരഞ്ഞെടുക്കും മുമ്പ് മണ്ണും ജലസേചനവും കൃഷിഭവനിൽ ചർച്ച ചെയ്യൂ.')
    else
      t('No other crop has a verified positive estimate.',
          'മറ്റൊരു വിളയ്ക്ക് ലാഭം പ്രതീക്ഷിക്കാൻ മതിയായ കണക്കില്ല.'),
  ].join(' ');
}
