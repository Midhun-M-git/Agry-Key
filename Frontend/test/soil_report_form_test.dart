import 'dart:convert';
import 'package:agrikey/screens/soil_report_form.dart';
import 'package:agrikey/services/api_service.dart';
import 'package:agrikey/services/soil_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  setUp(() =>
      SharedPreferences.setMockInitialValues({'access_token': 'fixture'}));
  tearDown(() => ApiService.clientOverride = null);
  test('reports retain measured clay, organic carbon and nutrient categories',
      () async {
    ApiService.clientOverride = MockClient((r) async {
      final data = jsonDecode(r.body) as Map;
      expect(data['clay_percent'], 18.5);
      expect(data['organic_carbon_percent'], 0.0);
      expect(data['phosphorus_status'], 'LOW');
      expect(data.containsKey('nitrogen_status'), isFalse);
      return http.Response(jsonEncode({...data, 'id': 19}), 201);
    });
    final saved = await SoilService.submitReport(
        profileId: 3,
        plotId: 8,
        lab: 'Fixture lab',
        issueDate: '2026-12-20',
        ph: 5.8,
        clay: 18.5,
        organicCarbon: 0.0,
        phosphorus: 'LOW');
    expect(saved.clayPercent, 18.5);
    expect(saved.phosphorusStatus, 'LOW');
  });
  Future<void> show(WidgetTester tester,
      {bool ml = false, int? plot = 8}) async {
    await tester.pumpWidget(MaterialApp(
        builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context)
                .copyWith(textScaler: TextScaler.linear(ml ? 2 : 1)),
            child: child!),
        home: Builder(
            builder: (context) => Scaffold(
                body: TextButton(
                    onPressed: () async {
                      final result = await Navigator.push<SoilReportItem>(
                          context,
                          MaterialPageRoute(
                              builder: (_) => SoilReportForm(
                                  profileId: 3,
                                  plots: const {
                                    8: 'Hill plot',
                                    9: 'Other plot'
                                  },
                                  initialPlotId: plot,
                                  ml: ml)));
                      if (context.mounted && result != null) {
                        ScaffoldMessenger.of(context).showSnackBar(
                            SnackBar(content: Text('Saved ${result.plotId}')));
                      }
                    },
                    child: const Text('Open'))))));
    await tester.tap(find.text('Open'));
    await tester.pumpAndSettle();
  }

  Future<void> save(WidgetTester tester) async {
    final button = find.byType(FilledButton);
    await tester.ensureVisible(button);
    await tester.pumpAndSettle();
    await tester.tap(button);
    await tester.pumpAndSettle();
  }

  Future<void> fill(WidgetTester tester, String key, String value) async {
    final field = find.byKey(ValueKey(key));
    await tester.ensureVisible(field);
    await tester.enterText(field, value);
    await tester.pump();
  }

  testWidgets(
      'authenticated POST retains inputs after failure and omits missing results',
      (tester) async {
    final requests = <http.Request>[];
    ApiService.clientOverride = MockClient((r) async {
      requests.add(r);
      if (requests.length == 1) throw http.ClientException('offline');
      return http.Response(
          jsonEncode({...jsonDecode(r.body) as Map, 'id': 11}), 201);
    });
    await show(tester);
    await fill(tester, 'lab', 'Field lab');
    await fill(tester, 'date', '03/01/2025');
    await fill(tester, 'ph', '6.1');
    await save(tester);
    expect(find.textContaining('Could not confirm'), findsOneWidget);
    expect(find.text('Field lab'), findsOneWidget);
    await save(tester);
    expect(find.text('Saved 8'), findsOneWidget);
    final r = requests.last;
    expect(r.url.path, '/api/v1/soil/report');
    expect(r.method, 'POST');
    expect(r.headers['authorization'], 'Bearer fixture');
    expect(jsonDecode(r.body), {
      'farmer_profile_id': 3,
      'plot_id': 8,
      'testing_lab_name': 'Field lab',
      'issue_date': '2025-01-03',
      'ph_level': 6.1
    });
  });
  testWidgets('missing plot and lab, invalid date and pH prevent saving',
      (tester) async {
    await show(tester, plot: null);
    await fill(tester, 'ph', 'NaN');
    await fill(tester, 'date', '31/02/2025');
    await save(tester);
    expect(find.text('Choose a plot'), findsOneWidget);
    expect(find.textContaining('Copy this from'), findsOneWidget);
    expect(find.textContaining('today or earlier'), findsOneWidget);
    expect(find.textContaining('from 0 to 14'), findsOneWidget);
  });
  testWidgets(
      'Malayalam form fits 320px at double text size and validates clay date',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(320, 568));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await show(tester, ml: true);
    await fill(tester, 'date', '01/01/2020');
    await fill(tester, 'clay', '23');
    await save(tester);
    expect(find.textContaining('365'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
