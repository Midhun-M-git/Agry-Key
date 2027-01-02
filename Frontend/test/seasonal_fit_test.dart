import 'package:agrikey/widgets/crop_options.dart';
import 'package:agrikey/utils/seasonal_fit.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  final today = DateTime.now()
      .toUtc()
      .add(const Duration(hours: 5, minutes: 30))
      .toIso8601String()
      .split('T')
      .first;
  final info = {'window': 'PUNCHA', 'as_of': today};
  Map<String, dynamic> field() => {
        'plot_id': 1,
        'plot_state': 'Kerala',
        'plot_district': 'Palakkad',
        'recent_temperature': 27,
        'recommendation_status': 'CROP_IDEAS_ONLY',
        'missing_evidence': ['temperature', 'moisture', 'et0'],
        'telemetry': <String, dynamic>{
          'area_acres': 2.07,
          'screening_soil': {'ph_level': 5.8},
          'seasonal_candidates': ['groundnut', 'banana', 'paddy'],
          'seasonal_details': {
            for (final id in ['groundnut', 'banana', 'paddy'])
              id: {...info, 'crop_name': id}
          },
        },
      };

  test(
      'conditional field checks never override an exclusion, budget or irrigation',
      () {
    final gate = <String, dynamic>{
      'crop_id': 'groundnut',
      'status': 'BLOCKED',
      'blocking_evidence': ['crop_feasibility', 'cost_coverage']
    };
    final data = field()
      ..['plot_soil'] = 'Red'
      ..['irrigation'] = false
      ..['crop_financial_gate_results'] = [gate];
    SeasonalFit? fit() => SeasonalFit.check(data, 'groundnut', info, today);
    expect(fit(), isNull);
    gate['conditional_field_option'] = true;
    expect(fit(), isNotNull);
    expect(SeasonalFit.check(data, 'paddy', info, today), isNull);
    gate['blocking_evidence'] = ['budget_match'];
    expect(fit(), isNull);
    gate['blocking_evidence'] = ['crop_feasibility'];
    data['telemetry']['excluded'] = {'groundnut': 'soil_ph'};
    expect(fit(), isNull);
  });

  testWidgets(
      'Palakkad field match precedes alternatives without promising returns',
      (tester) async {
    final key = GlobalKey<CropOptionsState>();
    Future<void> show(Map data, {String? planted}) async {
      await tester.pumpWidget(MaterialApp(
          home: Scaffold(
              body: SingleChildScrollView(
                  child: CropOptions(
                      key: key,
                      status: data,
                      current: planted,
                      ml: true,
                      onMarket: (_) {})))));
    }

    await show(field());
    expect(key.currentState!.firstChoice, contains('നിലക്കടല'));
    await show(field()..['irrigation'] = true);
    expect(find.byKey(const Key('first-crop-choice')), findsOneWidget);
    // Both pass the seasonal checks. The district banana survey recorded
    // a surplus while paddy had a loss after full costs.
    expect(key.currentState!.firstChoice, contains('വാഴ'));
    expect(key.currentState!.firstChoice, contains('2023–24'));
    expect(key.currentState!.firstChoice, contains('₹'));
    final paddyOnly = field()..['irrigation'] = true;
    paddyOnly['telemetry']['seasonal_candidates'] = ['paddy'];
    await show(paddyOnly);
    expect(key.currentState!.firstChoice, contains('നെല്ല്'));
    expect(find.text('വിപണി വില നോക്കാം • നെല്ല്'), findsOneWidget);
    expect(key.currentState!.firstChoice, contains('120'));
    expect(key.currentState!.firstChoice, contains('5.8'));
    expect(key.currentState!.firstChoice, contains('വെള്ളം'));
    expect(key.currentState!.firstChoice, contains('നഷ്ടം'));
    expect(key.currentState!.firstChoice, contains('പ്രവചനമല്ല'));
    expect(find.textContaining('₹'), findsWidgets);
    await show(field()..['irrigation'] = true, planted: 'Paddy');
    expect(key.currentState!.firstChoice, contains('വാഴ'));
    await show(field()..['irrigation'] = false);
    expect(key.currentState!.firstChoice, contains('നിലക്കടല'));
    await show(field()..['geo_resolution_status'] = 'AMBIGUOUS');
    expect(key.currentState!.firstChoice, isEmpty);
  });
  testWidgets(
      'lower buyer prices change the comparison without changing the recommendation',
      (tester) async {
    final key = GlobalKey<CropOptionsState>();
    final data = field()
      ..['irrigation'] = true
      ..['recent_plot_quotes'] = {
        'Banana': {
          'day': today,
          'district': 'Palakkad',
          'source': 'Agmarknet',
          'inr_per_kg': 60,
          'markets': 2
        }
      };
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: CropOptions(
                    key: key,
                    status: data,
                    compact: true,
                    onDiscuss: () {})))));
    final before = key.currentState!.summaryForHome;
    final banana = key.currentState!.surveyFor('banana')!;
    final whatIf = find.byKey(const Key('price-change'));
    await tester.ensureVisible(whatIf);
    await tester.tap(whatIf);
    await tester.pumpAndSettle();
    final difference = (banana.scenario!.kg * 48).round() - banana.cost;
    expect(find.textContaining('₹48.00/kg'), findsOneWidget);
    String shown() => tester
        .widget<Text>(find.textContaining('After full costs ·'))
        .data!
        .replaceAll(',', '');
    expect(shown(), contains('After full costs · ₹${difference.abs()}'));
    expect(
        shown(),
        contains(
            'After paid costs · ₹${((banana.scenario!.kg * 48).round() - banana.paidCost).abs()}'));
    await tester.tap(find.text('Same'));
    await tester.pumpAndSettle();
    expect(shown(), contains('banana at ₹60.00/kg'));
    expect(shown(), contains('After full costs · ₹${banana.net} left'));
    expect(key.currentState!.summaryForHome, before);
  });

  testWidgets('a negative market scenario is never promoted as a side crop',
      (tester) async {
    final key = GlobalKey<CropOptionsState>();
    final data = field()
      ..['irrigation'] = true
      ..['recent_plot_quotes'] = {
        'Banana': {
          'day': today,
          'district': 'Palakkad',
          'source': 'Agmarknet',
          'inr_per_kg': 41,
          'markets': 5
        }
      };
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: CropOptions(key: key, status: data, compact: true)))));
    expect(key.currentState!.suggestedCrop, 'paddy');
    expect(key.currentState!.summaryForHome, contains('loss'));
    expect(key.currentState!.summaryForHome, contains('/kg'));
    expect(key.currentState!.alternative, contains('groundnut'));
    expect(key.currentState!.firstChoice,
        isNot(contains('side crop, check banana')));
    // A short-season option with no survey of its own can lead. Keep the
    // other crops' evidence available in the expanded comparison.
    data['telemetry'].remove('screening_soil');
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: CropOptions(key: key, status: data, compact: true)))));
    expect(key.currentState!.suggestedCrop, 'groundnut');
    expect(key.currentState!.alternative, contains('full costs'));
    await tester.tap(find.text('Why and other crops'));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('survey-banana')), findsOneWidget);
    expect(key.currentState!.surveyFor('banana')!.scenario!.price, 41);
    expect(key.currentState!.surveyFor('paddy')!.saleKg, greaterThan(0));
  });

  test('reject stale advice, failed checks, conflicts and unknown location',
      () {
    SeasonalFit? check(Map data) =>
        SeasonalFit.check(data, 'paddy', info, today);
    for (final row in [
      field()..['cache_expired'] = true,
      field()..['plot_state'] = 'Tamil Nadu',
      field()..['lab_ph'] = 8,
      field()
        ..['crop_financial_gate_results'] = [
          {
            'crop_id': 'paddy',
            'blocking_evidence': ['crop_feasibility']
          }
        ],
      field()..['plot_soil'] = 'LOAM',
      field()
        ..['telemetry']
            ['screening_soil'] = {'ph_level': 5.8, 'soil_texture': 'LOAM'},
      field()..['recommendation_status'] = 'BUDGET_CONSTRAINED',
      field()..['recent_temperature'] = 39,
      field()..['plot_id'] = null,
      field()..['telemetry']['area_acres'] = 0.02,
      field()..['telemetry']['excluded'] = {'paddy': 'soil_ph'},
      field()
        ..['telemetry']['crop_outlook'] = {
          'paddy': {
            'as_of': today,
            'district': 'Palakkad',
            'forecast_days': 7,
            'temperature_days_in_range': 4
          }
        },
    ]) {
      expect(check(row), isNull);
    }
    expect(SeasonalFit.check(field(), 'paddy', info, '2001-01-01'), isNull);
  });
  test(
      'missing pH keeps a conditional seasonal choice without claiming a soil match',
      () {
    final status = field()..['telemetry']['screening_soil'] = {};
    final candidate = SeasonalFit.check(status, 'banana', info, today)!;
    expect(candidate.ph, isNull);
    expect(candidate.reason(false, false), contains('Check soil suitability'));
    expect(candidate.reason(false, false), isNot(contains('pH of')));
    status.remove('recent_temperature');
    expect(SeasonalFit.check(status, 'banana', info, today), isNull);
  });
  test(
      'saved fields need recent weather, a current window and a matching check date',
      () {
    final now = DateTime.now().toUtc();
    final saved = now.subtract(const Duration(hours: 18));
    final day = saved
        .add(const Duration(hours: 5, minutes: 30))
        .toIso8601String()
        .split('T')
        .first;
    final data = field()..['snapshot_utc'] = saved.toIso8601String();
    final detail = {
      ...info,
      'as_of': day,
      'planting_months': [DateTime.parse(today).month]
    };
    SeasonalFit? check() => SeasonalFit.check(data, 'banana', detail, today);
    expect(check(), isNotNull);
    expect(
        SeasonalFit.check(
            data, 'banana', {...detail, 'planting_months': []}, today),
        isNull);
    final allYear = {...detail, 'window': 'ALL_SEASON', 'planting_months': []};
    expect(SeasonalFit.check(data, 'banana', allYear, today), isNotNull);
    expect(SeasonalFit.check(data, 'paddy', allYear, today), isNull);
    data.remove('recent_temperature');
    expect(check(), isNull);
    data['recent_temperature'] = 28;
    data['snapshot_utc'] =
        now.subtract(const Duration(hours: 25)).toIso8601String();
    expect(check(), isNull);
  });
}
