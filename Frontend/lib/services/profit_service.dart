import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api_service.dart';

/// Client for the farmer-scoped Profit Intelligence API.
///
/// Endpoints (all under /api/v1/profit):
/// - POST /predict            run + persist a farm profit prediction
/// - GET  /predictions        list stored predictions
/// - GET  /predictions/{id}   fetch one stored prediction
/// - POST /outcomes           record a farmer-reported actual outcome
/// - GET  /predictions/{id}/outcomes  predicted-vs-actual comparison
/// - GET  /regional-supply    aggregated declared intentions (thresholded)
class ProfitService {
  const ProfitService();

  /// Runs the full profit pipeline for the authenticated farmer and persists
  /// an immutable prediction snapshot.
  Future<Map<String, dynamic>> predict(Map<String, dynamic> body) {
    return ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/profit/predict',
      body: body,
      timeout: ApiService.decisionPlanningTimeout,
    );
  }

  /// Lists the authenticated farmer's stored predictions (newest first).
  Future<Map<String, dynamic>> listPredictions({int limit = 20, int offset = 0}) {
    return ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/profit/predictions?limit=$limit&offset=$offset',
      timeout: ApiService.defaultTimeout,
    );
  }

  /// Fetches one stored prediction including full ranked results.
  Future<Map<String, dynamic>> getPrediction(int id) {
    return ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/profit/predictions/$id',
      timeout: ApiService.defaultTimeout,
    );
  }

  /// Records a farmer-reported actual outcome for a crop.
  Future<Map<String, dynamic>> recordOutcome(Map<String, dynamic> body) {
    return ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/profit/outcomes',
      body: body,
      timeout: ApiService.defaultTimeout,
    );
  }

  /// Predicted-vs-actual comparison for a stored prediction.
  Future<Map<String, dynamic>> getPredictionOutcomes(int id) {
    return ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/profit/predictions/$id/outcomes',
      timeout: ApiService.defaultTimeout,
    );
  }

  /// Aggregated declared crop intentions for a region (anonymized; crops
  /// below the minimum distinct-farmer threshold are withheld).
  Future<Map<String, dynamic>> regionalSupply({
    String? district,
    String? state,
    String? season,
  }) {
    final params = <String>[
      if (district != null && district.isNotEmpty)
        'district=${Uri.encodeQueryComponent(district)}',
      if (state != null && state.isNotEmpty)
        'state=${Uri.encodeQueryComponent(state)}',
      if (season != null && season.isNotEmpty)
        'season=${Uri.encodeQueryComponent(season)}',
    ];
    final suffix = params.isEmpty ? '' : '?${params.join('&')}';
    return ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/profit/regional-supply$suffix',
      timeout: ApiService.defaultTimeout,
    );
  }
}

final profitServiceProvider = Provider<ProfitService>((ref) {
  return const ProfitService();
});
