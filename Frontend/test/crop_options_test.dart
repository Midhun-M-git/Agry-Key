import 'package:agrikey/widgets/crop_reason.dart';
import 'package:agrikey/utils/crop_planning.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:agrikey/widgets/crop_options.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('old Kerala costs stay labelled and never cross state or crop',
      (tester) async {
    final status = <String, dynamic>{
      'plot_state': 'Kerala',
      'state_cost_history': {
        'source': 'https://www.ecostat.kerala.gov.in/dataset/66',
        'region': 'Kerala',
        'data_quality': 'HISTORICAL',
        'year': '2022-23',
        'unit': 'INR/ha',
        'cost_a': {
          'banana': {'annual': 243605},
          'paddy': {'autumn': 86182, 'winter': 78792, 'summer': 77261},
        },
      },
    };
    expect(historicalCostNote(status, 'banana', 'Banana', false),
        contains('98600 rupees per acre'));
    expect(historicalCostNote(status, 'paddy', 'നെല്ല്', true),
        contains('31300 മുതൽ 34900 വരെ'));
    expect(historicalCostNote(status, 'plantain', 'Plantain', false), isNull);
    status['telemetry'] = {
      'seasonal_candidates': ['banana']
    };
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(child: CropOptions(status: status)))));
    expect(find.text('Hear past costs'), findsOneWidget);
    status['plot_state'] = 'Tamil Nadu';
    expect(historicalCostNote(status, 'banana', 'Banana', false), isNull);
  });

  Future<void> show(WidgetTester tester, Map status, {bool ml = false}) =>
      tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: SingleChildScrollView(
                  child:
                      CropOptions(status: status, current: 'Paddy', ml: ml)))));

  testWidgets('a cached mandi quote cannot promote a seasonal crop',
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
    expect(find.text('Banana'), findsOneWidget);
    expect(find.textContaining('₹'), findsNothing);
    expect(find.textContaining('buyer’s offer'), findsNothing);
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
    expect(find.textContaining('We can’t confirm profit'), findsOneWidget);
    expect(find.textContaining('₹'), findsNothing);
  });

  testWidgets('plot economics change the lead crop and exclude losses',
      (tester) async {
    Map<String, dynamic> row(String id, int net) => {
          'crop_id': id,
          'crop_name': id,
          'expected_net_profit_inr': net,
          'total_cultivation_cost_inr': 400,
          'forecast_verified': true
        };
    for (final net in [900, 1200, -50]) {
      await show(tester, {
        'byCrop': {'banana': row('banana', 1000), 'ginger': row('ginger', net)}
      });
      final lead = net > 1000 ? 'ginger' : 'banana';
      expect(find.textContaining('one harvest. $lead costs'), findsOneWidget);
      expect(find.textContaining('For a side crop'),
          net > 0 ? findsOneWidget : findsNothing);
    }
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
    expect(find.text('ചെലവും പ്രതീക്ഷിക്കുന്ന ലാഭവും'), findsOneWidget);
    expect(find.textContaining('ലാഭം ഉറപ്പിച്ചിട്ടില്ല'), findsOneWidget);
    expect(find.textContaining('മണ്ണും വെള്ളവും'), findsOneWidget);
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
    expect(find.textContaining('The best crop'), findsNothing);
    expect(find.textContaining('Net profit  ₹12000.00'), findsOneWidget);
    expect(find.textContaining('Sales ₹20000.00 − total costs ₹8000.00'),
        findsOneWidget);
    expect(find.textContaining('net loss ₹2000.00'), findsNothing);
    expect(find.textContaining('includes ₹600.00'), findsOneWidget);
    expect(find.textContaining('reported Banana'), findsNothing);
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
    await tester.pumpWidget(const MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: CropReason(
                    id: 'banana', name: 'Banana', item: {}, status: {})))));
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
      'saved irrigated Palakkad plot offers a spoken calendar option without inventing profit',
      (tester) async {
    SharedPreferences.setMockInitialValues({});
    final now =
        DateTime.now().toUtc().add(const Duration(hours: 5, minutes: 30));
    final key = GlobalKey<CropOptionsState>();
    String? market;
    String? spoken;
    Future<void> showPlot(Map<String, dynamic> changes,
        {bool ml = true, double temp = 34}) async {
      final status = planningStatus({
        'plot_id': 11,
        'plot_district': 'Palakkad',
        'irrigation': true,
        ...changes,
      }, state: 'Kerala', acres: 2.13, temperature: temp, month: now.month);
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: SingleChildScrollView(
        child: SizedBox(
            width: 300,
            child: CropOptions(
              compact: true,
              key: key,
              status: status,
              ml: ml,
              onListen: (v) => spoken = v,
              onMarket: (v) => market = v,
            )),
      ))));
    }

    await showPlot({});
    final state = key.currentState!;
    expect(find.textContaining('ഈ മാസത്തെ സാധ്യത'), findsOneWidget);
    expect(state.suggestedCrop, isNotNull);
    expect(state.summaryForHome, contains('2023–24'));
    expect(state.summaryForHome, contains('₹'));
    expect(state.summaryForHome, isNot(contains('ലാഭം കണക്കാക്കിയിട്ടില്ല')));
    await tester.tap(find.text('കേൾക്കാം'));
    expect(spoken, contains(state.suggestedCrop!));
    await tester.tap(find.textContaining('വിപണി വില നോക്കാം'));
    expect(market, state.suggestedCrop);
    await showPlot({'plot_soil': 'CLAY_LOAM'}, ml: false, temp: 37.5);
    expect(state.suggestedCrop, 'Banana');
    expect(state.canCheckOffer, isTrue);
    expect(state.summaryForHome, contains('2023–24 district comparison'));
    expect(state.checkOffer(10), contains('loss'));
    expect(state.checkOffer(70), contains('left'));
    expect(state.conversationGuide()!.summary, contains('₹'));
    await showPlot({'irrigation': false}, ml: false);
    expect(state.suggestedCrop, isNot(anyOf('Paddy', 'Banana')));
    for (final change in [
      {'irrigation': null},
      {'lab_ph': 9.0},
      {'plot_id': null},
      {'geo_resolution_status': 'AMBIGUOUS'},
      {'cache_expired': true},
      {'recommendation_status': 'BUDGET_CONSTRAINED'},
      {'explicit_ideas': true, 'seasonal_crop_ideas': []},
    ]) {
      await showPlot(change, ml: false);
      expect(state.suggestedCrop, isNull, reason: change.toString());
      expect(state.canCheckOffer, isFalse);
    }
    expect(tester.takeException(), isNull);
  });

  testWidgets('modern ideas without telemetry withhold projections',
      (tester) async {
    await show(
        tester,
        planningStatus({
          'seasonal_crop_ideas': [
            {'crop_id': 'banana', 'crop_name': 'Banana'}
          ]
        }, state: 'Kerala', acres: 0.88, month: 12));
    await tester.tap(find.text('Details'));
    await tester.pumpAndSettle();
    expect(find.textContaining('₹'), findsNothing);
    expect(find.text('Calculate possible profit'), findsNothing);
  });

  testWidgets(
      'Malayalam offline calendar with large text needs no voice or prices',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: MediaQuery(
                data: const MediaQueryData(textScaler: TextScaler.linear(2)),
                child: SingleChildScrollView(
                    child: CropOptions(
                        ml: true,
                        current: 'Rice',
                        status: planningStatus({},
                            state: 'Kerala', acres: 0.88, month: 12)))))));
    expect(find.text('വാഴ'), findsOneWidget);
    expect(find.text('നിലക്കടല'), findsOneWidget);
    expect(find.text('നെല്ല്'), findsNothing);
    expect(find.textContaining('₹'), findsNothing);
    expect(tester.takeException(), isNull);
  });
}
