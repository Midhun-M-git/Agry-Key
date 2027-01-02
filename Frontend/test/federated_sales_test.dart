import 'dart:convert';
import 'dart:math';
import 'package:agrikey/services/api_service.dart';
import 'package:agrikey/services/farm_store.dart';
import 'package:agrikey/services/federated_sales.dart';
import 'package:agrikey/utils/federated_model.dart';
import 'package:agrikey/utils/crop_mix.dart';
import 'package:agrikey/utils/extra_income.dart';
import 'package:agrikey/widgets/federated_panel.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final day = DateTime.utc(2027, 1, 3);
  final before = day.subtract(const Duration(days: 1));
  String token(String owner) =>
      'mock.${base64Url.encode(utf8.encode(jsonEncode({
            'sub': owner,
            'exp': 2000000000
          })))}.mock';
  late FarmStore store;
  late FederatedSales sales;
  Map<String, dynamic> snapshot(
          {int version = 0, bool submitted = false, int profile = 7}) =>
      {
        'day': '2027-01-03',
        'profile_id': profile,
        'state': 'Kerala',
        'district': 'Palakkad',
        'protocol': 'sales-v1',
        'pool': 'a' * 64,
        'models': {
          for (final p in saleProducts)
            p: {
              'version': version,
              'weights': [
                version == 0
                    ? 0.0
                    : p == 'leaves'
                        ? -0.25
                        : 0.25,
                0.0,
                0.0
              ],
              'published': version == 0 ? null : '2027-01-02',
              'open': true,
              'submitted': submitted
            }
        }
      };
  setUp(() async {
    SharedPreferences.setMockInitialValues({'access_token': token('first')});
    store = (await FarmStore.open())!;
    sales = FederatedSales(store, 7, 'Kerala', 'Palakkad');
  });
  tearDown(() {
    ApiService.clientOverride = null;
  });

  test(
      'a second local round starts from downloaded weights and clips the whole vector',
      () {
    final examples = {
      'x': {'day': '2027-01-02', 'label': true}
    };
    final a = trainSaleModel([0, 0, 0], examples, day)!;
    final b = trainSaleModel(a, examples, day)!;
    expect(a[0], greaterThan(0));
    expect(b[0], lessThan(a[0]));
    expect(
        sqrt(a.fold<double>(0, (s, x) => s + x * x)), lessThanOrEqualTo(0.35));
    expect(trainSaleModel(a, examples, before), isNull);
    expect(trainSaleModel(a, examples, day.add(const Duration(days: 366))),
        isNull);
    expect(
        trainSaleModel(
                a,
                {
                  'x': {'day': '2027-01-02', 'label': false}
                },
                day)!
            .first,
        isNegative);
  });

  test(
      'no opt in, no training; editable offline results train next day and send only deltas',
      () async {
    final requests = <Map>[];
    var downloads = 0;
    ApiService.clientOverride = MockClient((r) async {
      expect(r.url.path, FederatedSales.endpoint);
      if (r.method == 'GET') {
        downloads++;
        return http.Response(jsonEncode(snapshot()), 200);
      }
      requests.add(jsonDecode(r.body));
      return http.Response(jsonEncode(snapshot(version: 1)), 200);
    });
    expect(await sales.record(42, 'banana', ExtraResult.gain, before), isFalse);
    expect(await sales.sync(day), SyncResult.disabled);
    expect(downloads, 0);
    await sales.consent(true);
    await sales.record(42, 'banana', ExtraResult.noBuyer, before);
    await sales.record(42, 'banana', ExtraResult.gain, before);
    await sales.record(42, 'stems', ExtraResult.loss, before);
    await sales.record(42, 'stems', null, before);
    await sales.record(42, 'paddy', ExtraResult.gain, day);
    expect(sales.today(42, 'banana', before), ExtraResult.gain);
    expect(sales.today(43, 'banana', before), isNull);
    expect(await sales.sync(day), SyncResult.submitted);
    final sent = requests.single;
    expect(
        sent.keys,
        unorderedEquals(
            ['protocol', 'profile_id', 'pool', 'consent', 'updates']));
    expect(sent['updates'].keys, unorderedEquals(['banana']));
    expect(
        sent['updates']['banana'].keys, unorderedEquals(['version', 'delta']));
    expect(sent['updates']['banana']['delta'], hasLength(3));
    expect(await sales.sync(day), SyncResult.waiting);
    expect(downloads, 1);
    expect(sales.cached(day)!.models['banana']!.signal(day), 1);
    expect(sales.cached(day.add(const Duration(days: 90))), isNull);
    expect(await sales.consent(false), isTrue);
    expect(sales.cached(day), isNull);
    expect(
        store.prefs.getKeys().where((k) => k.contains('fed_sales')), isEmpty);
  });

  test(
      'reconnect, stale version retraining, duplicate prevention and rollback defense',
      () async {
    await sales.consent(true);
    await sales.record(44, 'leaves', ExtraResult.gain, before);
    ApiService.clientOverride =
        MockClient((r) async => http.Response('{}', 500));
    expect(await sales.sync(day), SyncResult.offline);
    var attempts = 0;
    ApiService.clientOverride = MockClient((r) async {
      if (r.method == 'POST') {
        final input = jsonDecode(r.body);
        expect(input['updates']['leaves']['version'], attempts);
        if (++attempts == 1) return http.Response('{}', 409);
      }
      return http.Response(
          jsonEncode(
              snapshot(version: min(1, attempts), submitted: attempts == 2)),
          200);
    });
    expect(await sales.sync(day), SyncResult.submitted);
    expect(await sales.sync(day, force: true), SyncResult.ready);
    expect(attempts, 2);
    ApiService.clientOverride =
        MockClient((r) async => http.Response(jsonEncode(snapshot()), 200));
    expect(await sales.sync(day, force: true), SyncResult.offline);
    expect(sales.cached(day)!.models['leaves']!.version, 1);
  });

  test(
      'account switch or consent withdrawal during download cancels submission',
      () async {
    for (final switchAccount in [false, true]) {
      await sales.consent(true);
      await sales.record(1, 'straw', ExtraResult.loss, before);
      ApiService.clientOverride = MockClient((r) async {
        expect(r.method, 'GET');
        if (switchAccount) {
          await store.prefs.setString('access_token', token('second'));
        } else {
          await sales.consent(false);
        }
        return http.Response(jsonEncode(snapshot()), 200);
      });
      expect(await sales.sync(day), SyncResult.disabled);
      expect(sales.cached(day), isNull);
    }
    expect(
        FederatedSales((await FarmStore.open())!, 7, 'Kerala', 'Palakkad')
            .enabled,
        isFalse);
  });

  test('reject other profiles, malformed weights and wrong district', () {
    final bad = snapshot();
    bad['models']['banana']['weights'] = [5, 0, 0];
    for (final raw in [
      bad,
      snapshot(profile: 23),
      {...snapshot(), 'district': 'Idukki'}
    ]) {
      expect(() => SaleRound.parse(raw, 7, 'Kerala', 'Palakkad', day),
          throwsFormatException);
    }
  });

  test(
      'learned order explains ties without overriding water, price or local feedback',
      () {
    final model =
        SaleRound.parse(snapshot(version: 1), 7, 'Kerala', 'Palakkad', day);
    List<ExtraIdea> ideas(String crop, {bool own = false}) => extraIdeas(
        crop: crop,
        ml: false,
        irrigation: false,
        hasCattle: false,
        now: day,
        round: model,
        records: (k) =>
            own && k == ExtraKind.leaves ? {'2027-01-03': 'gain'} : null);
    expect(ideas('banana').first.kind, ExtraKind.stems);
    expect(extraOrderReason(ideas('banana'), false), contains('District'));
    expect(ideas('banana', own: true).first.kind, ExtraKind.leaves);
    expect(ideas('rice').last.blocked, isTrue);
    final rows = {
      for (final id in ['banana', 'paddy'])
        id: {'expected_net_profit_inr': 1000, 'total_cultivation_cost_inr': 100}
    };
    const signal = {'banana': -1, 'paddy': 1};
    const names = {'banana': 'Banana', 'paddy': 'Paddy'};
    expect(rankHarvests(rows, null, names, false, signals: signal).why,
        contains('District'));
    expect(
        rankHarvests(rows, null, names, false, signals: {'paddy': 1}).ids.first,
        'banana');
    rows['banana']!['expected_net_profit_inr'] = 1100;
    expect(rankHarvests(rows, null, names, false, signals: signal).ids.first,
        'banana');
  });

  testWidgets(
      'Malayalam opt in, actual result and stop sharing on small screen',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: SingleChildScrollView(
                child: SizedBox(
                    width: 295,
                    child: FederatedPanel(
                        sales: sales,
                        plot: 11,
                        ml: true,
                        product: 'banana',
                        label: 'വാഴ',
                        listen: (_) {},
                        refresh: () {}))))));
    Future<void> tap(Finder f) async {
      await tester.ensureVisible(f);
      await tester.pumpAndSettle();
      await tester.tap(f);
      await tester.pumpAndSettle();
    }

    await tap(find.text('അടുത്ത കർഷകരോടൊപ്പം പഠിക്കാം'));
    final consent = find.byKey(const Key('federated-consent'));
    await tap(consent);
    expect(sales.enabled, isTrue);
    await tap(find.byKey(const ValueKey('sale-gain')));
    expect(sales.today(11, 'banana', DateTime.now()), ExtraResult.gain);
    await tap(consent);
    expect(sales.enabled, isFalse);
    expect(tester.takeException(), isNull);
  });
}
