import 'package:agrikey/utils/decision_evidence_utils.dart';
import 'package:agrikey/utils/crop_brief.dart';
import 'package:agrikey/widgets/crop_options.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Malayalam introduction includes duration and downside loss', () {
    const brief = CropBrief(
        name: 'വാഴ',
        ml: true,
        leading: false,
        cost: 400,
        earnings: 1000,
        durationDays: 120,
        downside: -350);
    expect(brief.intro, contains('120 ദിവസമാണ്'));
    expect(brief.intro, contains('₹350 നഷ്ടം വരാം'));
  });

  testWidgets('Banana does not hide seasonal candidates', (tester) async {
    await tester.pumpWidget(const MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: CropOptions(current: 'Rice', status: {
      'byCrop': {
        'banana': {
          'crop_id': 'banana',
          'crop_name': 'Banana',
          'forecast_verified': true,
          'crop_duration_days': 120,
          'conservative_return_inr': -350,
          'total_cultivation_cost_inr': 400,
          'expected_net_profit_inr': 1000
        }
      },
      'telemetry': {
        'seasonal_candidates': [
          'banana',
          'paddy',
          'ginger',
          'groundnut',
          'ground_nut'
        ]
      }
    })))));
    expect(find.text('Banana'), findsOneWidget);
    expect(find.textContaining('120 days'), findsOneWidget);
    expect(find.textContaining('could lose ₹350'), findsOneWidget);
    expect(find.text('Estimated net profit'), findsOneWidget);
    expect(find.textContaining('Top choice'), findsNothing);
    expect(find.text('ginger'), findsOneWidget);
    expect(find.text('groundnut'), findsWidgets);
    expect(find.text('ground nut'), findsNothing);
    expect(find.text('paddy'), findsNothing);
    expect(find.text('Costs and estimated profit'), findsOneWidget);
    expect(find.text('Crops to consider this season'), findsOneWidget);
  });

  testWidgets(
      'typed ideas, stale evidence and explicit empty lists override legacy data',
      (tester) async {
    final response = <String, dynamic>{
      'recommended_alternatives': [
        {
          'crop_id': 'banana',
          'crop_name': 'Banana',
          'price_is_stale': true,
          'forecast_verified': true,
          'total_cultivation_cost_inr': 400,
          'expected_net_profit_inr': 1000
        }
      ],
      'seasonal_crop_ideas': [
        {
          'crop_id': 'banana',
          'crop_name': 'Banana',
          'profit_estimate_status': 'NOT_ESTIMATED'
        }
      ],
      'data_collection_status': {
        'telemetry': {
          'seasonal_candidates': ['ginger']
        }
      },
    };
    Future<void> show() => tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: CropOptions(status: comparisonStatus(response))))));
    await show();
    expect(find.text('Banana'), findsOneWidget);
    expect(find.text('ginger'), findsNothing);
    await tester.tap(find.text('Details'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Confirm the planting dates'), findsOneWidget);
    expect(find.textContaining('matches this month'), findsNothing);
    expect(find.textContaining('₹'), findsNothing);
    expect(find.textContaining('We can’t compare profits yet'), findsOneWidget);
    response['seasonal_crop_ideas'] = [];
    await show();
    expect(find.text('ginger'), findsNothing);
    expect(find.text('Banana'), findsNothing);
    expect(find.textContaining('No other crop'), findsOneWidget);
  });
  testWidgets('expired advice is dated and excludes cached income',
      (tester) async {
    await tester.pumpWidget(const MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: CropOptions(status: {
      'checked_on': '2026-01-01',
      'cache_expired': true,
      'byCrop': {
        'banana': {
          'crop_id': 'banana',
          'crop_name': 'Banana',
          'forecast_verified': true,
          'total_cultivation_cost_inr': 400,
          'expected_net_profit_inr': 1000
        }
      }
    })))));
    expect(
        find.textContaining('checked on 2026-01-01 · Stale'), findsOneWidget);
    expect(find.textContaining('₹'), findsNothing);
    expect(find.textContaining('live'), findsNothing);
  });

  testWidgets('canonical crop, explained exclusions and no financial leakage',
      (tester) async {
    await tester.pumpWidget(const MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: CropOptions(current: 'Banana (Nendran)', status: {
      'telemetry': {
        'seasonal_candidates': ['plantain', 'banana', 'groundnut', 'peanut'],
        'excluded': {'ginger': 'soil_ph'}
      }
    })))));
    expect(find.text('plantain'), findsNothing);
    expect(find.text('banana'), findsNothing);
    expect(find.text('peanut'), findsNothing);
    expect(find.text('groundnut'), findsOneWidget);
    await tester.tap(find.text('Why other crops were excluded'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Soil pH outside range'), findsOneWidget);
    expect(find.textContaining('₹'), findsNothing);
    for (final claim in ['profitable', 'best', 'stock', 'scheme', 'reported']) {
      expect(find.textContaining(claim), findsNothing);
    }
  });
  test('a failed typed gate overrides an otherwise verified card', () {
    final result = comparisonStatus({
      'crop_financial_gate_results': [
        {'crop_id': 'banana', 'status': 'BLOCKED'}
      ],
      'recommended_alternatives': [
        {
          'crop_id': 'plantain',
          'forecast_verified': true,
          'total_cultivation_cost_inr': 400,
          'expected_net_profit_inr': 1000
        }
      ]
    });
    expect(result['byCrop'], isEmpty);
  });
}
