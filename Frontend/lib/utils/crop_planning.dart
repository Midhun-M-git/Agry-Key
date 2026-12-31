// Kerala DES, Cost of Cultivation of Important Crops 2023–24.
// All holdings, ₹ per hectare. Output includes by-products. Cost A excludes
// imputed family labour, fixed capital interest and interest on land value.
// https://ecostat.kerala.gov.in/storage/publications/1905.pdf
typedef CropComparison = ({int output, int cost, String table});

CropComparison? historicalComparison(
    String id, String state, String window, double acres) {
  if (state.trim().toLowerCase() != 'kerala' || !acres.isFinite || acres <= 0) {
    return null;
  }
  final row = switch ((id, window)) {
    ('paddy', 'PUNCHA') => (137325, 74874, '2.1.3.8'),
    ('paddy', 'MUNDAKAN') => (124919, 78596, '2.1.2.8'),
    ('paddy', 'VIRIPPU') => (117719, 82488, '2.1.1.8'),
    ('banana', _) => (677923, 260472, '2.5.6'),
    ('tapioca', _) => (564427, 174039, '2.4.6'),
    ('ginger', _) => (1160056, 273571, '2.7.6'),
    _ => null,
  };
  if (row == null) return null;
  final ha = acres * 0.40468564224;
  return (
    output: (row.$1 * ha).round(),
    cost: (row.$2 * ha).round(),
    table: row.$3
  );
}

// Month matches from the backend's KAU/ICAR catalog. Calendar-only suggestions
// never override a server exclusion, a location problem or a financial gate.
Map<String, dynamic> planningStatus(
  Map<String, dynamic> status, {
  required String state,
  required double acres,
  required int month,
  double? temperature,
}) {
  final data = status['telemetry'];
  final telemetry =
      data is Map ? Map<String, dynamic>.from(data) : <String, dynamic>{};
  telemetry['area_acres'] = acres;
  final result = {...status, 'telemetry': telemetry, 'plot_state': state};
  final ideas = status['seasonal_crop_ideas'];
  if (ideas is List && ideas.isNotEmpty) {
    telemetry['seasonal_candidates'] = [
      for (final idea in ideas.whereType<Map>()) idea['crop_id']
    ];
    final details = telemetry['seasonal_details'];
    telemetry['seasonal_details'] = {
      for (final idea in ideas.whereType<Map>())
        idea['crop_id']: {
          'crop_name': idea['crop_name'],
          if (details is Map && details[idea['crop_id']] is Map)
            ...details[idea['crop_id']] as Map,
        }
    };
    return result;
  }
  if (telemetry['seasonal_candidates'] is List ||
      status['recommendation_status'] != null ||
      status['explicit_ideas'] == true ||
      status['geo_resolution_status'] == 'AMBIGUOUS' ||
      status['missing_evidence'] is List &&
          (status['missing_evidence'] as List).isNotEmpty ||
      state.trim().toLowerCase() != 'kerala' ||
      acres <= 0 ||
      month < 1 ||
      month > 12) {
    return result;
  }
  final calendar = <String, (String, int, int)>{
    if ([12, 1].contains(month)) 'paddy': ('PUNCHA', 18, 37),
    if ([6, 7].contains(month)) 'paddy': ('KHARIF', 18, 37),
    if (month == 10) 'paddy': ('MUNDAKAN', 18, 37),
    if (month == 11) 'paddy': ('RABI', 18, 37),
    'banana': ('ALL_SEASON', 16, 38),
    if ([12, 1, 2].contains(month)) 'groundnut': ('PUNCHA', 20, 38),
    if (month == 6) 'groundnut': ('VIRIPPU', 20, 38),
    if ([10, 11].contains(month)) 'groundnut': ('RABI', 20, 38),
    if ([2, 3, 4, 5, 9].contains(month)) 'tapioca': ('ALL_SEASON', 20, 38),
    if (month == 6) 'tapioca': ('KHARIF', 20, 38),
    if (month == 10) 'tapioca': ('MUNDAKAN', 20, 38),
    if (month == 11) 'tapioca': ('RABI', 20, 38),
    if (month == 2) 'ginger': ('MUNDAKAN', 18, 35),
  };
  if (temperature != null && temperature.isFinite) {
    calendar
        .removeWhere((id, row) => temperature < row.$2 || temperature > row.$3);
    telemetry['open_meteo'] = {'temperature_c': temperature};
  }
  telemetry['seasonal_candidates'] = calendar.keys.toList();
  telemetry['seasonal_details'] = {
    for (final e in calendar.entries)
      e.key: {
        'region': 'Kerala',
        'window': e.value.$1,
        'crop_name': e.key[0].toUpperCase() + e.key.substring(1),
        'temperature_range_c': [e.value.$2, e.value.$3],
      }
  };
  result['calendar_only'] = true;
  result['calendar_month'] = month;
  return result;
}
