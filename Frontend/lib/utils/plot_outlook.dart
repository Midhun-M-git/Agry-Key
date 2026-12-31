import '../models/weather.dart';
import '../services/planting_cycle.dart';
import 'decision_evidence_utils.dart';

String? priceOutlook(Map status, String crop, DateTime now, bool ml) {
  final data = status['byCrop'];
  if (data is! Map ||
      status['cache_expired'] == true ||
      status['geo_resolution_status'] == 'AMBIGUOUS') {
    return null;
  }
  final today = now
      .toUtc()
      .add(const Duration(hours: 5, minutes: 30))
      .toIso8601String()
      .substring(0, 10);
  for (final row in data.values.whereType<Map>()) {
    if (!sameCrop(crop, '${row['crop_id']}', '${row['crop_name']}') ||
        !isVerifiedFinancialScenario(row) ||
        row['price_is_stale'] != false ||
        row['price_source_type'] != 'VALIDATED_FORECAST') {
      continue;
    }
    final day = row['price_target_date'];
    final low = row['price_lower_inr_per_tonne'],
        high = row['price_upper_inr_per_tonne'];
    if (day is! String ||
        day.compareTo(today) < 0 ||
        DateTime.tryParse(day)?.toIso8601String().split('T').first != day ||
        low is! num ||
        high is! num ||
        !low.isFinite ||
        !high.isFinite ||
        low <= 0 ||
        high < low) {
      continue;
    }
    final range =
        '₹${(low / 1000).toStringAsFixed(2)}–₹${(high / 1000).toStringAsFixed(2)}';
    return ml ? '$day • കിലോയ്ക്ക് $range വരാം' : '$day forecast • $range/kg';
  }
  return null;
}

/// A specific day never borrows another day's probability. The weather model
/// also bounds the age of saved forecasts and filters malformed dates.
String? plotRain(WeatherData? weather, DateTime now, bool ml,
    {required bool cached, required bool planted, int? dayOffset}) {
  final updated = weather?.updatedAt;
  if (weather == null || updated == null || updated.isAfter(now)) return null;
  var days = weather.upcoming(now);
  if (dayOffset != null) {
    final target = now
        .toUtc()
        .add(Duration(hours: 5, minutes: 30, days: dayOffset))
        .toIso8601String()
        .split('T')
        .first;
    days = days.where((d) => d.date == target).toList();
  }
  final answer = rainOutlook(days, now, ml, planted: planted);
  if (answer == null || !cached) return answer;
  final time = updated
      .toUtc()
      .add(const Duration(hours: 5, minutes: 30))
      .toIso8601String();
  final label =
      '${time.substring(8, 10)}/${time.substring(5, 7)} ${time.substring(11, 16)}';
  return ml
      ? '$label-ന് സൂക്ഷിച്ച പ്രവചനം. $answer'
      : 'Forecast saved $label IST. $answer';
}

String? rainOutlook(List<ForecastDay> days, DateTime now, bool ml,
    {bool planted = true}) {
  final today = now.toUtc().add(const Duration(hours: 5, minutes: 30));
  ForecastDay? best;
  for (final day in days) {
    final chance = day.rainfallProbability;
    if (chance == null || !chance.isFinite || chance < 0 || chance > 100) {
      continue;
    }
    if (!List.generate(
            3,
            (i) =>
                today.add(Duration(days: i)).toIso8601String().substring(0, 10))
        .contains(day.date)) {
      continue;
    }
    if (best == null || chance > best.rainfallProbability!) best = day;
  }
  if (best == null) return null;
  final chance = best.rainfallProbability!.round();
  final date = best.date.substring(5).split('-').reversed.join('/');
  final outlook = ml
      ? '$date • മഴയ്ക്ക് $chance% സാധ്യത'
      : '$date • $chance% chance of rain';
  if (chance < 70 || !planted) return outlook;
  return ml
      ? '$outlook. വിളവെടുത്തത് മൂടി സൂക്ഷിക്കൂ.'
      : '$outlook. Keep harvested produce under cover.';
}

const malayalamCropNames = {
  'paddy': 'നെല്ല്',
  'banana': 'വാഴ',
  'groundnut': 'നിലക്കടല',
  'coconut': 'തെങ്ങ്',
  'tapioca': 'കപ്പ',
  'ginger': 'ഇഞ്ചി',
  'vegetables': 'പച്ചക്കറികൾ'
};

String cropLabel(String crop, bool ml) =>
    ml ? malayalamCropNames[crop.trim().toLowerCase()] ?? crop : crop;

String sellingStep(String crop, bool ml) {
  switch (canonicalCrop(crop)) {
    case 'banana':
      return ml
          ? 'കുലകൾ വലുപ്പം തിരിച്ച് ഓരോ ഗ്രേഡിനും രണ്ടു വാങ്ങുന്നവരോട് വില ചോദിക്കൂ.'
          : 'Sort bunches by size. Ask two buyers for a price for each grade.';
    case 'paddy':
      return ml
          ? 'നെല്ലിന്റെ ഈർപ്പം അളന്ന് വിലയിൽ എത്ര കുറയ്ക്കുമെന്ന് മില്ലിൽ ചോദിക്കൂ.'
          : 'Check grain moisture. Ask the mill how much it would deduct before agreeing to a price.';
    case 'groundnut':
      return ml
          ? 'തോടോടെയും പരിപ്പായും ലഭിക്കുന്ന വില ചോദിക്കൂ. തോട് നീക്കുന്ന ചെലവും ചോദിക്കൂ.'
          : 'Ask for offers on pods and kernels, including the shelling charge.';
    case 'ginger':
      return ml
          ? 'ഇഞ്ചി വലുപ്പം തിരിച്ച് ഓരോ ഗ്രേഡിനും വില ചോദിക്കൂ.'
          : 'Separate ginger by size and ask for offers by grade.';
    case 'tapioca':
      return ml
          ? 'കപ്പ പറിക്കും മുമ്പ് വാങ്ങുന്ന ആളും കൊണ്ടുപോകുന്ന സമയവും ഉറപ്പാക്കൂ.'
          : 'Confirm a buyer and pickup time before harvesting the roots.';
    default:
      return ml
          ? 'രണ്ടു വാങ്ങുന്നവരോട് വണ്ടിക്കൂലി കഴിഞ്ഞ് കിട്ടുന്ന വില ചോദിക്കൂ.'
          : 'Ask two buyers what they will pay after transport charges.';
  }
}
