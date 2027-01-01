import '../models/farm.dart';
import '../services/planting_cycle.dart';
import 'district_output_cost.dart';
import 'district_reference.dart';
import 'crop_scenario.dart';
import 'seasonal_fit.dart';

/// A survey comparison for the selected area. Deliberately separate from
/// byCrop, forecasts, budget checks and the farmer's actual income.
class SurveyMargin {
  final String district;
  final int output, cost, paidCost;
  final double? saleKg;
  final int harvests;
  int get afterPaidCosts => output - paidCost;
  final ({
    String day,
    String year,
    double price,
    double kg,
    int markets
  })? scenario;
  const SurveyMargin(this.district, this.output, this.cost, this.paidCost,
      {this.scenario, this.saleKg, this.harvests = 0});
  int get net => output - cost;

  static SurveyMargin? forFit(Map status, SeasonalFit fit) {
    final data = status['telemetry'];
    final district = status['plot_district'];
    if (status['plot_state'] != 'Kerala' ||
        district is! String ||
        status['plot_id'] == null ||
        data is! Map ||
        status['cache_expired'] == true ||
        status['geo_resolution_status'] == 'AMBIGUOUS' ||
        status['recommendation_status'] == 'BUDGET_CONSTRAINED') {
      return null;
    }
    final acres = data['area_acres'];
    if (acres is! num || !acres.isFinite || acres <= 0 || acres > 25000) {
      return null;
    }
    final details = data['seasonal_details'];
    final info = details is Map ? details[fit.id] : null;
    if (info is! Map) return null;
    // Local comparisons require a current, plot-screened calendar match.
    // They never enter the server's verified projections.
    if (status['calendar_only'] == true) {
      final today = DateTime.now()
          .toUtc()
          .add(const Duration(hours: 5, minutes: 30))
          .toIso8601String()
          .split('T')
          .first;
      final candidates = data['seasonal_candidates'];
      if (candidates is! List ||
          !candidates.contains(fit.id) ||
          SeasonalFit.calendarMatch(status, fit.id, info, today) == null) {
        return null;
      }
    }
    final key = fit.id == 'paddy' ? info['window'] : fit.id;
    if (fit.id == 'paddy' &&
        !const {'VIRIPPU', 'MUNDAKAN', 'PUNCHA'}.contains(key)) {
      return null;
    }
    final pair = districtOutputCost[key]?[district];
    if (pair == null || key is! String) return null;
    final paidRate = districtPaidCost(district, key);
    if (paidRate == null) return null;
    final ha = acres * 0.40468564224;
    final cost = (pair.$2 * ha).round();
    final paidCost = (paidRate * ha).round();
    final basis = saleBasis(fit.id);
    final yieldRef =
        basis == null ? null : referenceYield(district, basis.crop);
    final now =
        DateTime.now().toUtc().add(const Duration(hours: 5, minutes: 30));
    final own = plotHistory(status, fit.id, now);
    // A small set of self-reports can lower a plan, never increase its income
    // above the district yield. Historical output tables stay unchanged.
    final learned = own != null && yieldRef != null && own.rate < yieldRef.$2;
    final kg = yieldRef == null || basis == null
        ? null
        : (learned ? own.rate : yieldRef.$2) * 1000 * ha * basis.sold;
    final n = learned ? own.count : 0;
    final quotes = status['recent_plot_quotes'];
    if (basis != null && quotes is Map && quotes[basis.crop] is Map) {
      final quote = quotes[basis.crop] as Map;
      final price = quote['inr_per_kg'], markets = quote['markets'];
      final day = quote['day'];
      final when = day is String ? DateTime.tryParse('${day}T00:00:00Z') : null;
      if (yieldRef != null &&
          kg != null &&
          kg > 0 &&
          when != null &&
          day is String &&
          when.toIso8601String().substring(0, 10) == day &&
          !when.isAfter(now) &&
          now.difference(when).inDays <= 7 &&
          quote['source'] == 'Agmarknet' &&
          quote['district'] == district &&
          markets is int &&
          markets > 0 &&
          price is num &&
          price.isFinite &&
          price > 0) {
        final sales = kg * price;
        if (sales.isFinite && sales > 0) {
          return SurveyMargin(district, sales.round(), cost, paidCost,
              saleKg: kg,
              harvests: n,
              scenario: (
                day: day,
                year: yieldRef.$1,
                price: price.toDouble(),
                kg: kg,
                markets: markets
              ));
        }
      }
    }
    return SurveyMargin(district, (pair.$1 * ha).round(), cost, paidCost,
        saleKg: kg, harvests: n);
  }

  String costSummary(bool ml) => ml
      ? '2023–24 ജില്ലാ കണക്കിൽ ഈ വിസ്തീർണത്തിന് പണച്ചെലവ് ₹$paidCost. കുടുംബാധ്വാനവും ഭൂമിയുടെയും മൂലധനത്തിന്റെയും ചെലവും ചേർത്താൽ ആകെ ₹$cost.'
      : 'For this area, 2023–24 district costs were ₹$paidCost paid out and ₹$cost in total including family labour, land and capital.';

  String comparison(bool ml) {
    final quote = scenario;
    final outcome = net < 0
        ? (ml ? '₹${-net} നഷ്ടം' : '₹${-net} loss')
        : net == 0
            ? (ml ? 'ചെലവ് മാത്രം കിട്ടും' : 'break even')
            : (ml ? '₹$net മിച്ചം' : '₹$net surplus');
    if (quote == null) {
      return ml
          ? '2023–24 ജില്ലാ കണക്കിൽ ഈ വിസ്തീർണത്തിന് മുഴുവൻ ചെലവും കഴിഞ്ഞ് $outcome.'
          : '2023–24 district comparison for this area after full costs • $outcome.';
    }
    final rate = quote.price.toStringAsFixed(2);
    return ml
        ? '${quote.day} ലെ ₹$rate/കിലോ കിട്ടിയാൽ പഴയ വിളവും ചെലവും വച്ച് $outcome വരാം.'
        : 'At ₹$rate/kg (${quote.day}), past yield and full costs give about $outcome.';
  }

  String? buyerTarget(bool ml) {
    final kg = saleKg;
    if (kg == null || kg <= 0 || !kg.isFinite) return null;
    final floor = ((cost / kg * 100).ceil() / 100).toStringAsFixed(2);
    if (ml && harvests == 0) {
      return 'ചെലവിന് ₹$floor/കിലോ വേണം. വണ്ടിക്കൂലി വേറെ.';
    }
    final source = harvests > 0
        ? (ml
            ? 'ഈ സ്ഥലത്തെ $harvests വിളവെടുപ്പുകൾ'
            : '$harvests harvests here')
        : 'past district yields';
    return ml
        ? '$source പ്രകാരം ചെലവ് തിരികെ കിട്ടാൻ കിലോയ്ക്ക് ₹$floor വേണം. വണ്ടിക്കൂലി വേറെ.'
        : 'Based on $source, ₹$floor/kg covers past full costs before delivery.';
  }

  String? offer(double price, bool ml) {
    final kg = saleKg;
    if (kg == null ||
        kg <= 0 ||
        !kg.isFinite ||
        !price.isFinite ||
        price <= 0 ||
        price > 100000) {
      return null;
    }
    final value = (kg * price).round();
    final after = value - paidCost, full = value - cost;
    final source = harvests > 0
        ? (ml ? 'ഇവിടത്തെ $harvests വിളവെടുപ്പുകൾ' : '$harvests harvests here')
        : (ml ? 'ജില്ലയിലെ പഴയ വിളവ്' : 'past district yield');
    final rate = price.toStringAsFixed(2);
    final floor = ((cost / kg * 100).ceil() / 100).toStringAsFixed(2);
    final action = after < 0
        ? (ml
            ? 'ഈ വിലയ്ക്ക് നടും മുമ്പ് മറ്റൊരു വാങ്ങുന്നയാളോട് ചോദിക്കൂ. വണ്ടിക്കൂലി വേറെ.'
            : 'Check a second buyer before planting. Delivery is extra.')
        : full < 0
            ? (ml
                ? 'മുഴുവൻ ചെലവിന് കിലോയ്ക്ക് ₹$floor വേണം. വണ്ടിക്കൂലി വേറെ.'
                : 'Full costs need ₹$floor/kg plus delivery.')
            : (ml ? 'വണ്ടിക്കൂലി കുറയ്ക്കണം.' : 'Deduct delivery.');
    String amount(int n) => n < 0
        ? (ml ? '₹${-n} നഷ്ടം' : '₹${-n} loss')
        : (ml ? '₹$n മിച്ചം' : '₹$n left');
    return ml
        ? '$source പ്രകാരം ഏകദേശം ${kg.round()} കിലോ. ₹$rate നിരക്കിൽ ₹$value. 2023–24 പണച്ചെലവ് കഴിഞ്ഞ് ${amount(after)}. എല്ലാ ചെലവും ചേർത്താൽ ${amount(full)}. $action'
        : 'At ₹$rate/kg for about ${kg.round()} kg from $source, sales would be ₹$value. Using 2023–24 costs, ${amount(after)} after paid expenses. ${amount(full)} after full costs. $action';
  }

  String headline(bool ml) {
    final amount = '₹${net.abs()}';
    final result = net < 0
        ? (ml ? '$amount നഷ്ടം' : '$amount loss')
        : net == 0
            ? (ml ? 'ചെലവ് മാത്രം കിട്ടി' : 'Broke even')
            : (ml ? '$amount മിച്ചം' : '$amount surplus');
    final paid = afterPaidCosts < 0
        ? (ml
            ? 'പണച്ചെലവിന് ₹${afterPaidCosts.abs()} കുറവ്'
            : '₹${afterPaidCosts.abs()} short of paid costs')
        : (ml
            ? 'പണച്ചെലവ് കഴിഞ്ഞ് ₹$afterPaidCosts'
            : '₹$afterPaidCosts above paid costs');
    final full =
        ml ? 'എല്ലാ ചെലവും ചേർത്താൽ $result' : 'After full costs • $result';
    final quote = scenario;
    if (quote != null) {
      final rate = quote.price.toStringAsFixed(2);
      return ml
          ? '${quote.day} ലെ ₹$rate/കിലോ കിട്ടിയാൽ • $paid. $full'
          : 'At ₹$rate/kg (${quote.day}) • $paid. $full';
    }
    return ml
        ? '2023–24 ജില്ലാ കണക്ക് • $paid. $full'
        : '2023–24 district comparison • $paid. $full';
  }

  String basis(bool ml) {
    final quote = scenario;
    if (quote != null) {
      final kg = quote.kg.round();
      final source = harvests > 0
          ? (ml
              ? 'ഈ സ്ഥലത്തെ $harvests വിളവെടുപ്പുകൾ'
              : '$harvests harvests on this plot')
          : (ml
              ? '${quote.year} ലെ ജില്ലാ വിളവ്'
              : '$district yield from ${quote.year}');
      final floor = ((cost / quote.kg * 100).ceil() / 100).toStringAsFixed(2);
      return ml
          ? '$source പ്രകാരം ഏകദേശം $kg കിലോ വിൽക്കാം. ${quote.markets} ചന്തകളിലെ അഗ്മാർക്ക്നെറ്റ് വിലയിൽ ₹$output. പണച്ചെലവ് ₹$paidCost. 2023–24 ആകെ ചെലവ് ₹$cost. വണ്ടിക്കൂലി കൂടാതെ ചെലവ് കിട്ടാൻ കിലോയ്ക്ക് ₹$floor വേണം.'
          : 'About $kg kg to sell using $source. Output ₹$output at the Agmarknet median across ${quote.markets} markets. Full 2023–24 costs ₹$cost including ₹$paidCost paid out. Break even at ₹$floor/kg before delivery.';
    }
    return ml
        ? 'ഈ വിസ്തീർണത്തിന് 2023–24 ലെ $district ജില്ലാ കണക്ക്. ഉപോൽപ്പന്നങ്ങൾ ഉൾപ്പെടെ മൂല്യം ₹$output. പണച്ചെലവ് ₹$paidCost. കുടുംബാധ്വാനവും ഭൂമിയുടെയും മൂലധനത്തിന്റെയും ചെലവും ഉൾപ്പെടെ ₹$cost. ഈ വർഷത്തെ പ്രവചനമല്ല.'
        : 'For this area, $district in 2023–24 had ₹$output in output including by-products, ₹$paidCost paid out and ₹$cost in full costs including family labour, land and capital. This year’s income can differ.';
  }
}

// Compare only field-screened alternatives from one district survey.
// Unknown returns never become zero. Do not move a historical loss ahead
// of an unpriced field match. Never mix trial returns and survey costs.
void orderSurveyOptions(
    List<SeasonalFit> fits, Map<String, SurveyMargin> margins) {
  if (fits.length < 2) return;
  final positive = fits.where((f) => (margins[f.id]?.net ?? 0) > 0).toList();
  if (positive.isEmpty) return;
  // Do not compare old output values directly with repriced harvests.
  if (positive.any((fit) => margins[fit.id]?.scenario != null)) {
    positive.removeWhere((fit) => margins[fit.id]?.scenario == null);
  }
  positive.sort((a, b) {
    final diff = margins[b.id]!.net.compareTo(margins[a.id]!.net);
    return diff != 0 ? diff : a.compare(b);
  });
  fits.removeWhere(positive.contains);
  fits.insertAll(0, positive);
}

enum FarmUnit { birds, animals, fish }

Map<FarmUnit, String> incomeSteps(
    SavedFarmProfile? farm, String crop, bool ml) {
  if (farm == null) return {};
  String t(String en, String mal) => ml ? mal : en;
  final steps = <FarmUnit, String>{};
  final stock = farm.livestock.where((a) => a.headCount > 0);
  final birds = farm.poultry.where((a) => a.birdCount > 0);
  final ponds = farm.aquaculture
      .where((a) => a.pondSizeAcres.isFinite && a.pondSizeAcres > 0);
  final dairy = stock.any((a) => a.purpose.trim().toUpperCase() == 'DAIRY');
  final eggs = birds.any((a) => a.purpose.trim().toUpperCase() == 'EGGS');
  if (stock.isNotEmpty) {
    final n = stock.fold<int>(0, (sum, a) => sum + a.headCount);
    final straw = canonicalCrop(crop) == 'paddy' &&
        stock.any((a) => const {'cow', 'cattle', 'buffalo', 'പശു', 'എരുമ'}
            .contains(a.animalType.trim().toLowerCase()));
    steps[FarmUnit.animals] = straw
        ? t('Before selling straw, compare the buyer’s offer with what replacement bedding for your animals would cost.',
            'വൈക്കോൽ വിൽക്കും മുമ്പ് തൊഴുത്തിൽ പകരം വിരിക്കാൻ എത്ര ചെലവാകുമെന്ന് നോക്കൂ. അതിലും കൂടുതൽ വില കിട്ടുമോ എന്ന് ചോദിക്കൂ.')
        : dairy
            ? t('Compare milk buyers after fat-based deductions and collection charges for the same litres.',
                'ഒരേ അളവ് പാലിന് കൊഴുപ്പും ശേഖരണച്ചെലവും കണക്കാക്കി കൂടുതൽ തുക തരുന്നയാളെ നോക്കൂ.')
            : t('For your $n animals, compare delivered feed quotes for the same weight and quality.',
                'നിങ്ങളുടെ $n മൃഗങ്ങൾക്ക് ഒരേ തൂക്കവും ഗുണവുമുള്ള തീറ്റ വീട്ടിലെത്തിക്കാൻ രണ്ടു കടകളിൽ വില ചോദിക്കൂ.');
  }
  if (birds.isNotEmpty) {
    final n = birds.fold<int>(0, (sum, a) => sum + a.birdCount);
    steps[FarmUnit.birds] = eggs
        ? t('Compare a weekly egg pickup with shop delivery. Count trays, breakage and travel before choosing.',
            'മുട്ട വീട്ടിൽ വന്ന് എടുക്കുന്ന വിലയും കടയിലെ വിലയും ചോദിക്കൂ. ട്രേ, പൊട്ടുന്ന മുട്ട, യാത്രച്ചെലവ് എന്നിവയും നോക്കൂ.')
        : t('For your $n birds, ask two buyers for the same live-weight rate basis, including pickup fees.',
            '$n പക്ഷികൾക്ക് ഒരേ തൂക്കത്തിൽ വണ്ടിക്കൂലി കുറച്ചുള്ള വില രണ്ടു വാങ്ങുന്നവരോട് ചോദിക്കൂ.');
  }
  if (ponds.isNotEmpty) {
    final species = ponds.first.fishSpecies.trim();
    steps[FarmUnit.fish] = t(
        'Before harvesting ${species.isEmpty ? "fish" : species}, compare pond pickup with market sales after ice and transport.',
        'മീൻ പിടിക്കും മുമ്പ് കുളത്തിൽ വന്ന് എടുക്കുന്ന വില ചോദിക്കൂ. ഐസും വണ്ടിക്കൂലിയും കഴിഞ്ഞുള്ള ചന്തവിലയുമായി താരതമ്യം ചെയ്യൂ.');
  }
  return steps;
}
