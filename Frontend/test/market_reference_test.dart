import 'package:agrikey/services/market_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('saved district prices are bounded, dated and never live', () async {
    SharedPreferences.setMockInitialValues({});
    final now = MarketPrice.indiaTime(DateTime.now());
    String day(int age) =>
        now.subtract(Duration(days: age)).toIso8601String().split('T').first;
    final row = {
      'crop': 'Banana',
      'price': 2500,
      'unit': 'quintal',
      'state': 'Kerala',
      'district': 'Palakkad',
      'official_source': 'AGMARKNET',
      'validation_status': 'VALID',
      'is_live': true,
      'data_quality': 'LIVE',
      'observation_date': day(0)
    };
    await DistrictPriceCache.write('Kerala', 'Palakkad', [
      row,
      {...row, 'district': 'Thrissur'},
      {...row, 'validation_status': 'REJECTED'},
      {...row, 'price': -1},
      {...row, 'observation_date': day(8)},
      {...row, 'observation_date': day(-1)}
    ]);
    Future<List<MarketPrice>> read(String district, String crop) =>
        DistrictPriceCache.read('Kerala', district, crop);
    final price = (await read('Palakkad', 'banana')).single;
    expect(price.isLive, isFalse);
    final spoken = price.spokenPrice(ml: false);
    expect(spoken, contains('Reference price'));
    expect(spoken, contains(day(0)));
    expect(spoken, contains('25 rupees per kilogram'));
    expect(spoken, contains('before selling'));
    expect(price.price, 2500);
    expect(price.observationDate, day(0));
    expect(await read('Thrissur', ''), isEmpty);
    expect(await read('Palakkad', 'paddy'), isEmpty);
    expect(
        await DistrictPriceCache.read('Tamil Nadu', 'Palakkad', ''), isEmpty);
    await DistrictPriceCache.write('Kerala', 'Palakkad', []);
    expect(await read('Palakkad', ''), isEmpty);
  });
}
