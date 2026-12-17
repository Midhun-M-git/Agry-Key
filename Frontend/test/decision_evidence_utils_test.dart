import 'package:agrikey/utils/decision_evidence_utils.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('isVerifiedFinancialScenario', () {
    test('accepts a verified forecast with finite profit and positive cost', () {
      expect(
        isVerifiedFinancialScenario({
          'forecast_verified': true,
          'expected_net_profit_inr': 12500.0,
          'total_cultivation_cost_inr': 4000.0,
        }),
        isTrue,
      );
    });

    test(
        'rejects unverified, incomplete, non-finite, and non-positive evidence',
        () {
      final scenarios = <Map<String, Object?>>[
        {
          'forecast_verified': false,
          'expected_net_profit_inr': 10,
          'total_cultivation_cost_inr': 2,
        },
        {
          'forecast_verified': true,
          'total_cultivation_cost_inr': 2,
        },
        {
          'forecast_verified': true,
          'expected_net_profit_inr': double.nan,
          'total_cultivation_cost_inr': 2,
        },
        {
          'forecast_verified': true,
          'expected_net_profit_inr': double.infinity,
          'total_cultivation_cost_inr': 2,
        },
        {
          'forecast_verified': true,
          'expected_net_profit_inr': 10,
          'total_cultivation_cost_inr': 0,
        },
        {
          'forecast_verified': true,
          'expected_net_profit_inr': 10,
          'total_cultivation_cost_inr': '2',
        },
      ];

      for (final scenario in scenarios) {
        expect(isVerifiedFinancialScenario(scenario), isFalse);
      }
    });

    test('rejects values that are not map records', () {
      expect(isVerifiedFinancialScenario(null), isFalse);
      expect(isVerifiedFinancialScenario('verified'), isFalse);
    });
  });

  group('seasonalCropIdeasFromResponse', () {
    test('parses non-financial candidates as a separate response type', () {
      final ideas = seasonalCropIdeasFromResponse({
        'seasonal_crop_ideas': [
          {
            'crop_id': 'paddy',
            'crop_name': 'Paddy',
            'suitability_status': 'CONDITIONAL',
            'unverified_inputs': ['soil_ph'],
            'profit_estimate_status': 'NOT_ESTIMATED',
          },
          {
            'crop_id': 'banana',
            'crop_name': 'Banana',
            'profit_estimate_status': 'ESTIMATED',
            'expected_net_profit_inr': 9000,
          },
        ],
      });

      expect(ideas, hasLength(1));
      expect(ideas.single['crop_id'], 'paddy');
      expect(ideas.single['profit_estimate_status'], 'NOT_ESTIMATED');
      expect(ideas.single.containsKey('expected_net_profit_inr'), isFalse);
    });

    test('supports older telemetry responses without profit fields', () {
      final ideas = seasonalCropIdeasFromResponse({
        'data_collection_status': {
          'telemetry': {'seasonal_candidates': ['paddy']},
        },
      });

      expect(ideas, hasLength(1));
      expect(ideas.single['crop_id'], 'paddy');
      expect(ideas.single['profit_estimate_status'], 'NOT_ESTIMATED');
      expect(ideas.single.containsKey('expected_net_profit_inr'), isFalse);
    });
  });
}
