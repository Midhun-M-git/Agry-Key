import 'dart:convert';
import 'package:agrikey/services/farm_reference.dart';
import 'package:agrikey/screens/market_screen.dart';
import 'package:agrikey/utils/plot_dialogue.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final now = DateTime.utc(2026, 12, 30);

  test(
      'Kerala procurement replaces national support only for the right crop and season',
      () {
    SupportPrice? price(String crop, {String state = 'Kerala', DateTime? on}) =>
        SupportPrice.lookup(state, crop, on ?? now);
    expect(price('Paddy')!.amount, '31');
    expect(price('Paddy')!.speak(false), contains('Supplyco'));
    expect(price('Paddy', state: 'Tamil Nadu')!.amount, '24.41');
    expect(price('Paddy (Dhan) Grade A')!.amount, '24.61');
    expect(price('Groundnut')!.amount, '75.17');
    expect(price('Groundnut')!.speak(true), contains('തോടോടുകൂടിയ'));
    expect(price('Paddy', on: DateTime.utc(2026, 11))!.supplyco, isFalse);
    expect(price('Paddy', on: DateTime.utc(2027, 6, 30, 18, 30)), isNull);
    expect(price('Paddy', on: DateTime.utc(2026, 9)), isNull);
    for (final crop in [
      'Groundnut oil',
      'Groundnut kernel',
      'Rice',
      'Paddy Straw',
      'Green maize'
    ]) {
      expect(price(crop), isNull);
    }
    expect(marketCropQuery('ഇന്നത്തെ നിലക്കടലയുടെ വില എത്ര?'), 'Groundnut');
    expect(marketCropQuery('nellu vila ethra'), 'Paddy');
    expect(marketCropQuery('मूंगफली'), 'Groundnut');
    expect(SupportPrice.matches('Groundnut', 'Groundnut oil'), isFalse);
    expect(SupportPrice.matches('Groundnut', 'Groundnut pods (raw)'), isFalse);
    expect(SupportPrice.matches('Paddy', 'Paddy straw'), isFalse);
    expect(
        SupportPrice.matches('Paddy', 'Paddy(Fine/Superfine/Grade A)'), isTrue);
    expect(
        SupportPrice.lookup(
            'Kerala', 'Paddy(Fine/Superfine/Grade A)', DateTime.utc(2026, 12)),
        isNull);
    expect(SupportPrice.matches('Paddy', 'Paddy (Dhan) Common'), isTrue);
  });

  test('bundled DES rows are dated, product and district specific, and expire',
      () async {
    Future<Map> data(String crop) async =>
        jsonDecode(await rootBundle.loadString('assets/${crop}_des.json'));
    final raw = await data('paddy');
    final paddy = FarmHistory.parse(raw, 'paddy', 'Palakkad', now)!;
    expect(paddy.month, '2026-10');
    expect(paddy.perKg, {'Alathur': 30.12, 'Palakkad': 30.30});
    expect(paddy.describe(false), contains('October 2026'));
    expect(FarmHistory.parse(raw, 'groundnut', 'Palakkad', now), isNull);
    expect(
        FarmHistory.parse({...raw, 'is_live': true}, 'paddy', 'Palakkad', now),
        isNull);
    final groundnut = await data('groundnut');
    final row = FarmHistory.parse(groundnut, 'groundnut', 'Palakkad', now)!;
    expect(row.describe(true), contains('ഡിസംബർ 2025'));
    expect(row.perKg, {'Chittur': 58.0});
    expect(FarmHistory.parse(groundnut, 'groundnut', 'Thrissur', now), isNull);
    expect(
        FarmHistory.parse(
            groundnut, 'groundnut', 'Palakkad', DateTime.utc(2027, 1)),
        isNull);
  });

  test(
      'failed spoken lookup invites a buyer bid without assuming MSP as income',
      () async {
    String? quote;
    double? bid;
    final d = PlotDialogue(
        () => (
              planted: null,
              suggested: 'Groundnut',
              summary: '',
              reason: null,
              price: null,
              rain: null
            ),
        true,
        quote: (_) async => quote,
        support: (crop) => SupportPrice.lookup('Kerala', crop, now),
        canCheckOffer: () => true,
        offer: (amount) {
          bid = amount;
          return 'checked';
        });
    final response = await d.resolve(d.answer('ഇന്ന് നിലക്കടലയുടെ വില എത്ര?')!);
    expect(response, contains('75.17'));
    expect(d.awaitingOffer, isTrue);
    expect(bid, isNull);
    expect(d.answer('൬൦'), 'checked');
    expect(bid, 60);
    quote = 'local daily price';
    expect(await d.resolve(d.answer('groundnut price today')!), quote);
    expect(d.awaitingOffer, isFalse);
    expect(d.answer('paddy price today'), isNull);
  });

  test('paddy support keeps the two-buyer follow-up active for a planted field',
      () async {
    final d = PlotDialogue(
        () => (
              planted: 'Paddy',
              suggested: null,
              summary: '',
              reason: null,
              price: null,
              rain: null
            ),
        false,
        quote: (_) async => null,
        support: (crop) => SupportPrice.lookup('Kerala', crop, now));
    final reply = await d.resolve(d.answer('ഇന്നത്തെ നെല്ലിന്റെ വില എത്ര?')!);
    expect(reply, contains('31 rupees'));
    expect(reply, contains('selling costs'));
    d.answer('yes');
    expect(d.takeComparisonRequest(), isTrue);
  });
}
