import 'package:agrikey/services/market_service.dart';
import 'package:agrikey/widgets/voice_text_field.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('Palakkad banana prices retain paise in the card and speech', () {
    const banana = MarketPrice(crop: 'Banana', price: 4250, unit: 'quintal');
    expect(banana.priceLabel, '₹4,250 / quintal (₹42.50/kg)');
    expect(
        banana.spokenPrice(ml: false), contains('42.50 rupees per kilogram'));
    expect(banana.spokenPrice(ml: true), contains('42.50 രൂപ'));
    const tonne = MarketPrice(crop: 'Paddy', price: 22880, unit: 'tonne');
    expect(tonne.priceLabel, '₹22,880 / tonne (₹22.88/kg)');
    const kg = MarketPrice(crop: 'Paddy', price: 35.31, unit: 'kg');
    expect(kg.priceLabel, '₹35.31 / kg');
    const bunch = MarketPrice(crop: 'Banana', price: 240, unit: 'bunch');
    expect(bunch.priceLabel, '₹240 / bunch');
    expect(bunch.spokenPrice(ml: false), contains('240 rupees per bunch'));
  });

  testWidgets('market search accepts a visible tap or the keyboard search key',
      (tester) async {
    final controller = TextEditingController();
    addTearDown(controller.dispose);
    final queries = <String>[];
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: VoiceTextField(
                controller: controller,
                hintText: 'Crop',
                searchAction: true,
                onSubmitted: queries.add))));
    await tester.enterText(find.byType(TextField), 'Banana');
    await tester.tap(find.byTooltip('Search'));
    await tester.pump();
    await tester.enterText(find.byType(TextField), 'നെല്ല്');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    expect(queries, ['Banana', 'നെല്ല്']);
  });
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
