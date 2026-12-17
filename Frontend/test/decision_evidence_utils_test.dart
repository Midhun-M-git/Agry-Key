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
}
