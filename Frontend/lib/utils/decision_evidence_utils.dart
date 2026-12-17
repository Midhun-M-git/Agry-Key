/// Whether a crop alternative has complete, verified financial evidence.
///
/// Keep this predicate shared by dashboard and crop-advisory surfaces so that
/// an alternative is never presented as financially verified in only one view.
bool isVerifiedFinancialScenario(Object? value) {
  if (value is! Map) return false;

  final expectedNet = value['expected_net_profit_inr'];
  final totalCost = value['total_cultivation_cost_inr'];
  return value['forecast_verified'] == true &&
      expectedNet is num &&
      expectedNet.isFinite &&
      totalCost is num &&
      totalCost.isFinite &&
      totalCost > 0;
}

/// Parses the API's non-financial seasonal candidates without promoting them
/// to income-card scenarios. Older servers fall back to telemetry candidate IDs.
List<Map<String, dynamic>> seasonalCropIdeasFromResponse(
    Map<String, dynamic> response) {
  final raw = response['seasonal_crop_ideas'];
  if (raw is List) {
    return [
      for (final item in raw.whereType<Map>())
        if (item['crop_id'] is String &&
            (item['crop_name'] is String) &&
            item['profit_estimate_status'] == 'NOT_ESTIMATED')
          Map<String, dynamic>.from(item),
    ];
  }

  final dataStatus = response['data_collection_status'];
  final telemetry = dataStatus is Map ? dataStatus['telemetry'] : null;
  final legacyIds = telemetry is Map ? telemetry['seasonal_candidates'] : null;
  if (legacyIds is! List) return const [];
  return [
    for (final rawId in legacyIds)
      if (rawId is String && rawId.trim().isNotEmpty)
        {
          'crop_id': rawId.trim(),
          'crop_name': rawId.trim(),
          'suitability_status': 'CONDITIONAL',
          'unverified_inputs': const <String>[],
          'profit_estimate_status': 'NOT_ESTIMATED',
        },
  ];
}
