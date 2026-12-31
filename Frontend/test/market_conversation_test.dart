import 'package:agrikey/utils/market_conversation.dart';
import 'package:agrikey/utils/market_query.dart';
import 'package:agrikey/services/market_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final now = DateTime.now();
  final today = MarketPrice.indiaTime(now);
  String day(int age) =>
      today.subtract(Duration(days: age)).toIso8601String().split('T').first;
  final row = {
    'crop': 'Banana',
    'mandi': 'A',
    'grade': 'A',
    'price': 4250,
    'unit': 'quintal',
    'state': 'Kerala',
    'district': 'Palakkad',
    'validation_status': 'VALID',
    'official_source': 'AGMARKNET',
    'observation_date': day(0)
  };
  late MarketConversation talk;
  int calls = 0;
  setUp(() async {
    calls = 0;
    SharedPreferences.setMockInitialValues({});
    await DistrictPriceCache.write('Kerala', 'Palakkad', [
      row,
      {...row, 'mandi': 'B', 'grade': 'B', 'price': 3750},
      {...row, 'crop': 'Banana - Green', 'price': 9000},
      {...row, 'crop': 'Tomato', 'unit': 'basket'},
      {...row, 'crop': 'Rice', 'observation_date': day(8)},
    ]);
    talk = MarketConversation(load: (s, d) async {
      calls++;
      throw Exception('lost connection');
    });
  });
  Future<String> say(String q, {bool ml = false, bool offline = true}) =>
      talk.prepare(q, 'Kerala', 'Palakkad', ml)!(offline);

  test('official commodity spellings, distinct grades and the next town',
      () async {
    await DistrictPriceCache.write('Kerala', 'Palakkad', [
      {...row, 'crop': 'Paddy(Common)', 'price': 2441},
      {...row, 'crop': 'Paddy Straw', 'price': 320},
      {...row, 'crop': 'Bhindi(Ladies Finger)', 'price': 2250},
      {...row, 'crop': 'Bhindi(Ladies Finger)', 'price': 2180, 'grade': 'B'},
      {...row, 'crop': 'Bhindi(Ladies Finger)', 'price': 2230, 'mandi': 'Town'},
    ]);
    expect(await say('paddy price'), contains('24.41 rupees'));
    expect(await say('next'), contains('No more'));
    expect(await say('വെണ്ടയ്ക്ക വില', ml: true), contains('Bhindi'));
    expect(await say('where else'), contains('Town'));
    expect(await say('next'), contains('No more'));
  });

  test(
      'daily report continues into a quote, weight and replacement fares without a network call',
      () async {
    final report = await say('market report');
    expect(report, contains(day(0)));
    expect(report, isNot(contains('Rice')));
    expect(await say('banana'), contains('42.50 rupees per kilogram'));
    expect(await say('what about one hundred kg?'), contains('₹4250.00'));
    expect(await say('transport 250 rupees'), contains('₹4000.00'));
    expect(await say('transport 200'), contains('₹4050.00'));
    expect(await say('where else?'), contains('Grade B'));
    expect(await say('transport 15'), contains('First say the weight'));
    expect(await say('one quintal'), contains('₹3750.00'));
    expect(await say('repeat'), contains('₹3750.00'));
    expect(await say('four thousand rupees'), contains('₹250.00 more'));
    await say('banana price');
    expect(await say('twenty'), contains('₹850.00'));
    expect(await say('100'), contains('₹750.00'));
    expect(calls, 0);
  });
  test('Malayalam, Manglish, Hindi and Tamil price questions', () async {
    expect(await say('ഇന്നത്തെ വാഴപ്പഴം വില എത്ര?', ml: true),
        contains('42.50 രൂപ'));
    expect(await say('നൂറ് കിലോ', ml: true), contains('4250.00'));
    expect(await say('വണ്ടിക്കൂലി ൨൫൦ രൂപ', ml: true), contains('4000.00'));
    expect(await say('innu vazha vila ethra'), contains('Banana'));
    expect(await say('आज केले का भाव'), contains('Banana'));
    expect(await say('இன்று தக்காளி விலை'), contains('Tomato'));
    expect(marketCropQuery('ಟೊಮೇಟೊ ಬೆಲೆ'), 'Tomato');
    expect(marketCropQuery('టమాటా ధర'), 'Tomato');
    expect(marketCropQuery('টমেটো দাম'), 'Tomato');
  });
  test(
      'fallback uses exact commodity, rejects mixed amounts, other locations and unknown weights',
      () async {
    expect(await say('what is the price of banana today?', offline: false),
        contains('Reference price'));
    expect(calls, 1);
    expect(await say('-5kg'), contains('one weight'));
    expect(await say('2 kg 3 kg'), contains('one weight'));
    expect(await say('1.25 kg'), contains('₹53.13'));
    expect(await say('transport 150 per kg'), isNot(contains('₹')));
    expect(await say('how much is tomato today?'), contains('basket'));
    expect(await say('100 kg'), contains('no confirmed weight'));
    expect(talk.prepare('100 kg', 'Kerala', 'Thrissur', false), isNull);
    expect(await say('tomato price'), contains('Tomato'));
    expect(talk.prepare('will it rain', 'Kerala', 'Palakkad', false), isNull);
    expect(talk.prepare('5 kg', 'Kerala', 'Palakkad', false), isNull);
    expect(talk.prepare('price today', 'Kerala', 'Palakkad', false), isNull);
  });
  test('stale and cross-day callbacks cannot supply a quote', () async {
    var clock = now;
    talk = MarketConversation(
        clock: () => clock,
        load: (s, d) async {
          clock = now.add(const Duration(days: 1));
          return [MarketPrice.fromJson(row)];
        });
    expect(await say('banana price', offline: false), contains('Ask again'));
    expect(talk.prepare('100 kg', 'Kerala', 'Palakkad', false), isNull);
  });
  test(
      'a saved directory excludes future, malformed and expired reports and preserves state',
      () {
    final a = {
      'state': 'Gujarat',
      'district': 'Surat',
      'markets': 1,
      'commodities': 2,
      'latest': day(1)
    };
    final rows = ReportingDistrict.parse([
      a,
      {...a, 'latest': day(0), 'state': 'Bihar'},
      {...a, 'latest': day(8)},
      {...a, 'markets': 0},
      {...a, 'latest': day(-1)},
      {...a, 'latest': 'unknown'}
    ], now);
    expect(rows.map((r) => r.state), ['Bihar', 'Gujarat']);
  });
}
