import 'package:agrikey/utils/crop_planning.dart';
import 'package:shared_preferences/shared_preferences.dart';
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

  testWidgets(
      'a priced option opens before calendar-only crops and checks a buyer offer',
      (tester) async {
    final day = DateTime.now()
        .toUtc()
        .add(const Duration(hours: 5, minutes: 30))
        .toIso8601String()
        .split('T')
        .first;
    SharedPreferences.setMockInitialValues({
      'kerala_market_v1_Palakkad':
          '[{"crop":"Banana","state":"Kerala","district":"Palakkad","mandi":"A","official_source":"AGMARKNET","validation_status":"VALID","observation_date":"$day","unit":"kg","modal_price":50}]'
    });
    await show(tester, const {
      'plot_state': 'Kerala',
      'plot_district': 'Palakkad',
      'plot_soil': 'LOAM',
      'district_yield_history': {
        'Banana': {
          'unit': 't/ha',
          'region': 'Palakkad',
          'source': 'Kerala DES EARAS',
          'value': 11.565,
          'applicable_season': '2023-24',
          'missing_status': 'AVAILABLE'
        }
      },
      'telemetry': {
        'seasonal_candidates': ['groundnut', 'banana'],
        'area_acres': 0.88,
        'open_meteo': {'temperature_c': 33},
        'seasonal_details': {
          'banana': {'crop_name': 'Banana'}
        }
      }
    });
    await tester.pumpAndSettle();
    expect(find.text('Planning estimate only'), findsOneWidget);
    expect(find.text('Top choice for this plot'), findsNothing);
    expect(find.textContaining('Before planting Banana'), findsOneWidget);
    final offer = find.text('Check a buyer’s offer');
    await tester.ensureVisible(offer);
    await tester.tap(offer);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).first, '20');
    await tester.enterText(find.byType(TextField).last, '5000');
    await tester.pump();
    expect(find.textContaining('Possible loss'), findsOneWidget);
    expect(find.textContaining('₹21.42/kg'), findsOneWidget);
    await tester.enterText(find.byType(TextField).first, '30');
    await tester.pump();
    expect(find.textContaining('Amount left'), findsOneWidget);
    await tester.enterText(find.byType(TextField).last, '-10');
    await tester.pump();
    expect(find.textContaining('non-negative'), findsOneWidget);
  });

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
    await tester.tap(find.text('Details'));
    await tester.pumpAndSettle();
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
    expect(find.text('Talk about Banana'), findsOneWidget);
    await tester.tap(find.text('Details'));
    await tester.pumpAndSettle();
    expect(find.textContaining('₹1000'), findsOneWidget);
    expect(
        find.textContaining('Ranked for lower downside risk'), findsOneWidget);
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

  testWidgets('plot costs, trip estimate, fertilizer and limited coverage',
      (tester) async {
    await show(tester, const {
      'byCrop': {
        'banana': {
          'crop_id': 'banana',
          'crop_name': 'Banana',
          'forecast_verified': true,
          'expected_net_profit_inr': 12000,
          'conservative_return_inr': -2000,
          'optimistic_return_inr': 15000,
          'total_cultivation_cost_inr': 8000,
          'investment_requirement_inr': 7500,
          'included_transport_inr': 600
        }
      },
      'telemetry': {
        'area_acres': 2,
        'crop_outlook': {
          'banana': {
            'other_plot_reports': 4,
            'matching_plot_reports': 0,
            'district': 'Palakkad',
            'forecast_days': 6,
            'temperature_days_in_range': 5,
            'as_of': '2026-12-17'
          }
        }
      }
    });
    expect(find.text('Talk about Banana'), findsOneWidget);
    await tester.tap(find.text('Details'));
    await tester.pumpAndSettle();
    expect(find.textContaining('The best crop to grow is Banana because'),
        findsOneWidget);
    expect(find.textContaining('Net profit  ₹12000.00'), findsOneWidget);
    expect(find.textContaining('Sales ₹20000.00 − total costs ₹8000.00'),
        findsOneWidget);
    expect(find.textContaining('net loss ₹2000.00'), findsOneWidget);
    expect(find.textContaining('includes ₹600.00'), findsOneWidget);
    expect(find.textContaining('0 reported Banana'), findsOneWidget);
    expect(find.textContaining('5 of 6 days'), findsOneWidget);
    await tester.ensureVisible(find.text('Estimate transport and fertilizer'));
    await tester.tap(find.text('Estimate transport and fertilizer'));
    await tester.pumpAndSettle();
    const inputs = ['10', '2', '20', '100', '150', '25'];
    for (var i = 0; i < inputs.length; i++) {
      await tester.enterText(find.byType(TextFormField).at(i), inputs[i]);
      await tester.pump();
    }
    expect(find.textContaining('net profit of ₹12100.00'), findsOneWidget);
    expect(find.textContaining('totalling ₹500.00'), findsOneWidget);
    expect(find.textContaining('50.00 kg'), findsOneWidget);
    await tester.enterText(find.byType(TextFormField).at(2), '0');
    await tester.pump();
    expect(find.textContaining('totalling'), findsNothing);
  });

  testWidgets(
      'farmer figures show a separate estimate including loss and break-even',
      (tester) async {
    await show(tester, const {
      'telemetry': {
        'seasonal_candidates': ['banana']
      }
    });
    await tester.tap(find.text('Details'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Calculate possible profit'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextFormField).first, '5000');
    await tester.pump();
    expect(find.textContaining('Your estimate'), findsNothing);
    for (final entry in {
      '8000': 'Net loss  ₹3000.00',
      '5000': 'Break-even  ₹0.00',
      '4000': 'Net profit  ₹1000.00'
    }.entries) {
      await tester.enterText(find.byType(TextFormField).at(1), entry.key);
      await tester.pump();
      expect(find.text(entry.value), findsOneWidget);
    }
  });

  test('calendar works offline but never overrides a server decision', () {
    Map plan(Map<String, dynamic> data, {String state = 'Kerala'}) =>
        planningStatus(data,
            state: state, acres: 0.88, month: 12, temperature: 34);
    expect(plan({})['telemetry']['seasonal_candidates'],
        ['paddy', 'banana', 'groundnut']);
    expect(plan({}, state: 'Tamil Nadu')['calendar_only'], isNull);
    expect(
        plan({'recommendation_status': 'LOCATION_REQUIRED'})['calendar_only'],
        isNull);
    expect(
        plan({
          'telemetry': {'seasonal_candidates': []}
        })['calendar_only'],
        isNull);
    expect(
        plan({'explicit_ideas': true, 'seasonal_crop_ideas': []})[
            'calendar_only'],
        isNull);
    expect(
        historicalComparison('banana', 'Tamil Nadu', 'ALL_SEASON', 1), isNull);
    expect(
        historicalComparison('paddy', 'Kerala', 'PUNCHA', 1 / 0.40468564224)
            ?.cost,
        74874);
  });

  testWidgets(
      'modern ideas without telemetry show plot comparison and profit from kg',
      (tester) async {
    await show(
        tester,
        planningStatus({
          'seasonal_crop_ideas': [
            {'crop_id': 'banana', 'crop_name': 'Banana'}
          ]
        }, state: 'Kerala', acres: 0.88, month: 12));
    expect(find.textContaining('Margin over Cost A'), findsOneWidget);
    await tester.tap(find.text('Details'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Calculate possible profit'));
    await tester.tap(find.text('Calculate possible profit'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Use harvest and selling price'));
    await tester.tap(find.text('Use harvest and selling price'));
    await tester.pumpAndSettle();
    for (final entry
        in {'harvest': '800', 'perKg': '30', 'expenses': '15000'}.entries) {
      await tester.enterText(
          find.byKey(PageStorageKey<String>(entry.key)), entry.value);
      await tester.pump();
    }
    expect(find.textContaining('Net profit  ₹9000.00'), findsOneWidget);
    expect(find.textContaining('The best crop'), findsNothing);
  });

  testWidgets(
      'Malayalam users can compare crops without losing their own figures',
      (tester) async {
    await show(
        tester, planningStatus({}, state: 'Kerala', acres: 0.88, month: 12),
        ml: true);
    expect(find.textContaining('2.5.6'), findsOneWidget);
    await tester.tap(find.text('വിശദാംശങ്ങൾ'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('ലാഭം കണക്കാക്കുക'));
    await tester.pumpAndSettle();
    await tester.enterText(
        find.byKey(const PageStorageKey<String>('sales')), '30000');
    await tester.enterText(
        find.byKey(const PageStorageKey<String>('expenses')), '12000');
    await tester.pump();
    expect(find.textContaining('₹18000.00'), findsOneWidget);
    FocusManager.instance.primaryFocus?.unfocus();
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.widgetWithText(ChoiceChip, 'നിലക്കടല'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ChoiceChip, 'നിലക്കടല'));
    await tester.pumpAndSettle();
    expect(find.textContaining('₹18000.00'), findsNothing);
    await tester.tap(find.widgetWithText(ChoiceChip, 'വാഴ'));
    await tester.pumpAndSettle();
    expect(find.textContaining('₹18000.00'), findsOneWidget);
  });
}
