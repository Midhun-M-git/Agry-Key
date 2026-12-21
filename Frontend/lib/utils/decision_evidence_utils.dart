import '../services/planting_cycle.dart';

/// Whether a crop alternative has complete, verified financial evidence.
///
/// Keep this predicate shared by dashboard and crop-advisory surfaces so that
/// an alternative is never presented as financially verified in only one view.
bool isVerifiedFinancialScenario(Object? value) {
  if (value is! Map) return false;

  final expectedNet = value['expected_net_profit_inr'];
  final totalCost = value['total_cultivation_cost_inr'];
  return value['forecast_verified'] == true &&
      (!value.containsKey('price_is_stale') ||
          value['price_is_stale'] == false) &&
      (!value.containsKey('price_source_type') ||
          value['price_source_type'] == 'VALIDATED_FORECAST') &&
      (!value.containsKey('cost_items_inr') ||
          (value['cost_items_inr'] is Map &&
              (value['cost_items_inr'] as Map).isNotEmpty &&
              (value['cost_items_inr'] as Map)
                  .values
                  .every((v) => v is num && v.isFinite && v >= 0))) &&
      value['data_quality'] != 'STALE' &&
      value['suitability_status'] != 'INFEASIBLE' &&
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

Map<String, dynamic> comparisonStatus(Map<String, dynamic> result) {
  final raw = result['data_collection_status'];
  final alternatives = result['recommended_alternatives'];
  final gates = result['crop_financial_gate_results'];
  final blocked = {
    if (gates is List)
      for (final gate in gates.whereType<Map>())
        if (gate['status'] != 'FINANCIAL_CHECKS_PASSED')
          canonicalCrop('${gate['crop_id']}')
  };
  final status = result['recommendation_status'];
  final eligible = result['geo_resolution_status'] != 'AMBIGUOUS' &&
      (status == null || status == 'VALIDATED_FINANCIAL');
  return {
    if (raw is Map) ...Map<String, dynamic>.from(raw),
    if (result['recommendation_status'] is String)
      'recommendation_status': result['recommendation_status'],
    'seasonal_crop_ideas': seasonalCropIdeasFromResponse(result),
    'explicit_ideas': result['seasonal_crop_ideas'] is List,
    'geo_resolution_status': result['geo_resolution_status'],
    'crop_financial_gate_results': result['crop_financial_gate_results'],
    'stale_warnings': result['stale_warnings'],
    'comparison_risk_preference': result['comparison_risk_preference'],
    if (eligible && alternatives is List)
      'byCrop': {
        for (final item in alternatives.whereType<Map>())
          if (isVerifiedFinancialScenario(item) &&
              item['crop_id'] is String &&
              !blocked.contains(canonicalCrop(item['crop_id'])))
            item['crop_id']: item,
      },
  };
}
