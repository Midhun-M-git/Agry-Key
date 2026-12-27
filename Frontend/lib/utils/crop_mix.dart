import '../models/farm.dart';
import '../services/planting_cycle.dart';
import 'seasonal_fit.dart';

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
    return t(
        '${names[id]} costs about $cost rupees. Estimated net $net rupees. If price falls 10% with the same yield, net $down rupees.',
        '${names[id]} ചെലവ് ഏകദേശം $cost രൂപ. മിച്ചം $net രൂപ. വിളവ് മാറാതെ വില പത്തു ശതമാനം കുറഞ്ഞാൽ മിച്ചം $down രൂപ.');
  }

  return [
    if (rows.isNotEmpty)
      t('Highest estimated net for one harvest.',
          'ഒരു വിളവെടുപ്പിൽ പ്രതീക്ഷിക്കുന്ന ഏറ്റവും കൂടുതൽ മിച്ചം.'),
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
