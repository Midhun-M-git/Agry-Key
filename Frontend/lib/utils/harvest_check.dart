import 'dart:convert';
import 'package:uuid/uuid.dart';
import '../core/api_config.dart';
import 'decision_evidence_utils.dart';

/// Explicit clipboard export only. Never include account, location or plot IDs.
Map<String, Object>? harvestForecast(Map status, Map row) {
  if (!isVerifiedFinancialScenario(row) ||
      status['cache_expired'] == true ||
      status['plot_id'] == null ||
      row['price_is_stale'] != false ||
      row['price_source_type'] != 'VALIDATED_FORECAST') {
    return null;
  }
  final data = status['telemetry'];
  final acres = data is Map ? data['area_acres'] : null;
  final crop = row['crop_id'];
  final basis = row['cost_basis'];
  if (acres is! num ||
      !acres.isFinite ||
      acres <= 0 ||
      crop is! String ||
      !RegExp(r'^[a-zA-Z0-9_-]{1,60}$').hasMatch(crop) ||
      !const {'A2', 'A2+FL', 'C2'}.contains(basis)) {
    return null;
  }
  return {
    'kind': 'agry.forecast.v1',
    'version': ApiConfig.appVersion,
    'crop': crop,
    'acres': acres,
    'basis': basis as String,
    'cost_paise': ((row['total_cultivation_cost_inr'] as num) * 100).round(),
    'net_paise': ((row['expected_net_profit_inr'] as num) * 100).round(),
  };
}

String exportForecast(Map<String, Object> forecast) => jsonEncode({
      ...forecast,
      'id': const Uuid().v4(),
      'saved_utc': DateTime.now().toUtc().toIso8601String(),
    });
