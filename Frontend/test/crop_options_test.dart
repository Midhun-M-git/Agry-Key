import 'package:agrikey/widgets/crop_options.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  Future<void> show(WidgetTester tester, Map status, {bool ml = false}) =>
      tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: SingleChildScrollView(
                  child:
                      CropOptions(status: status, current: 'Paddy', ml: ml)))));

  testWidgets('seasonal reasons exclude planted crop and withhold profit',
      (tester) async {
    await show(tester, const {
      'telemetry': {
        'seasonal_candidates': ['paddy', 'banana'],
        'soilgrids': {'ph_level': 6.1},
        'seasonal_details': {
          'banana': {
            'crop_name': 'Banana',
            'region': 'Kerala',
            'window': 'ALL_SEASON',
            'ph_range': [5, 8],
            'source': 'Fixture',
            'as_of': '2026-12-17'
          }
        }
      }
    });
    expect(find.text('Banana'), findsOneWidget);
    expect(find.text('paddy'), findsNothing);
    expect(find.textContaining('Kerala ALL SEASON'), findsOneWidget);
    expect(find.textContaining('6.1'), findsOneWidget);
    expect(
        find.textContaining('Confirm the local temperature'), findsOneWidget);
    expect(find.textContaining('Profit is unverified'), findsOneWidget);
    expect(find.textContaining('₹'), findsNothing);
  });

  testWidgets('verified alternatives retain explanation and risk',
      (tester) async {
    await show(tester, const {
      'byCrop': {
        'banana': {
          'crop_id': 'banana',
          'crop_name': 'Banana',
          'expected_net_profit_inr': 1000,
          'total_cultivation_cost_inr': 400,
          'forecast_verified': true,
          'explanation': 'Ranked for lower downside risk',
          'main_risks': ['Price volatility']
        }
      }
    });
    expect(find.textContaining('₹1000'), findsOneWidget);
    expect(find.text('Ranked for lower downside risk'), findsOneWidget);
    expect(find.text('Price volatility'), findsOneWidget);
  });

  testWidgets('older API and missing matches are handled', (tester) async {
    await show(
        tester,
        const {
          'telemetry': {
            'season': 'RABI',
            'seasonal_candidates': ['banana']
          }
        },
        ml: true);
    expect(find.text('വാഴ'), findsOneWidget);
    await show(tester, const {
      'telemetry': {
        'seasonal_candidates': ['paddy']
      }
    });
    expect(find.textContaining('No other crop'), findsOneWidget);
    await show(tester, const {
      'missing_evidence': ['location'],
      'telemetry': {
        'seasonal_candidates': ['banana']
      }
    });
    expect(find.textContaining('Confirm one plot'), findsOneWidget);
  });
}
