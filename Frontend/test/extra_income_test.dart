import 'package:agrikey/utils/extra_income.dart';
import 'package:agrikey/utils/plot_dialogue.dart';
import 'package:agrikey/widgets/extra_income_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  final today = DateTime.utc(2027, 1, 1, 19);
  List<ExtraIdea> ideas(String crop,
          {bool? water = true,
          bool ml = false,
          Map<ExtraKind, Map>? history}) =>
      extraIdeas(
          crop: crop,
          ml: ml,
          irrigation: water,
          hasCattle: true,
          now: today,
          records: (k) => history?[k]);
  PlotDialogue dialogue(String Function() crop,
          {bool ml = false, ExtraKind? initial, bool? water = true}) =>
      PlotDialogue(
          () => (
                planted: crop(),
                suggested: null,
                summary: '',
                price: null,
                reason: null,
                rain: null
              ),
          ml,
          openingExtra: initial,
          extraIdeas: () => ideas(crop(), ml: ml, water: water));
  test('side products respect crop, water and household use', () {
    expect(ideas('Ginger'), isEmpty);
    expect(
        dialogue(() => 'paddy').answer('fish farming'), contains('pesticide'));
    expect(dialogue(() => 'നെല്ല്', ml: true).answer('മീൻ കൃഷി'),
        contains('ഫിഷറീസ്'));
    expect(ideas('വാഴ').first.kind, ExtraKind.leaves);
    expect(ideas('rice').first.reason, contains('bedding'));
    for (final water in [null, false, true]) {
      final d = dialogue(() => 'നെല്ല്', water: water);
      expect(d.answer('fish in paddy field'),
          contains(water == false ? 'no irrigation' : 'pesticide'));
      final reply = d.answer('check extra income');
      expect(reply, contains(water == true ? 'lost rice' : 'unconfirmed'));
      expect(d.extraPrompt != null, water == true);
    }
  });
  test(
      'plot-specific learning uses one corrected result a day and expires old reports',
      () {
    final h = ExtraHistory.read({
      '2025-12-31': 'gain',
      'bad': 'noBuyer',
      '2027-01-03': 'loss',
      '2027-01-01': 'invalid'
    }, today);
    expect(h.days, isEmpty);
    expect(h.today, '2027-01-02');
    expect(extraHistoryKey(3, ExtraKind.stems),
        isNot(extraHistoryKey(4, ExtraKind.stems)));
    final records = h.update(ExtraResult.noBuyer);
    final alt = ideas('banana', history: {ExtraKind.leaves: records});
    expect(alt.first.kind, ExtraKind.stems);
    expect(
        extraOrderReason(alt, false), contains('no buyer for Banana leaves'));
    expect(alt.last.explanation(false), contains('1 without a buyer'));
    final changed = ExtraHistory.read(records, today).update(ExtraResult.gain);
    expect(changed, {'2027-01-02': 'gain'});
    expect(ExtraHistory.read(changed, today).update(null), isEmpty);
    expect(ideas('banana', history: {ExtraKind.leaves: changed}).first.kind,
        ExtraKind.leaves);
    expect(
        ideas('rice', water: false, history: {ExtraKind.riceFish: changed})
            .first
            .kind,
        ExtraKind.straw);
  });
  test('a speech check stays with its crop and does not count rejected units',
      () {
    var crop = 'banana';
    final d = dialogue(() => crop);
    expect(d.answer('other income'), contains('caterer'));
    expect(d.answer('why'), contains('healthy leaves'));
    expect(d.answer('next idea'), contains('processor'));
    expect(d.answer('banana leaves'), contains('per leaf'));
    expect(d.answer('check extra income'), contains('lost fruit'));
    expect(d.answer('20 plus 40 kg'), contains('lost fruit'));
    expect(d.answer('20 plus 40 plus 180'), contains('240 rupees'));
    expect(d.answer('200 kg'), contains('leaves'));
    expect(d.answer('200 leaves'), contains('per leaf'));
    expect(d.answer('4 per kg'), contains('per leaf'));
    final result = d.answer('4 per leaf');
    expect(result, contains('₹560 extra'));
    expect(result, contains('₹1.20 per leaf'));
    expect(result, contains('₹480 extra'));
    expect(d.extraPrompt, isNull);
    d.answer('check extra income');
    crop = 'paddy';
    expect(d.answer('100'), contains('changed'));
    expect(d.extraPrompt, isNull);
  });
  test('Malayalam return and stress calculation uses rupees and paise', () {
    final d = dialogue(() => 'banana', ml: true, initial: ExtraKind.leaves);
    expect(d.opening(), contains('വാഴയില'));
    expect(d.answer('൫൦ രൂപ പിന്നെ ൪൫ രൂപ'), contains('ഇല'));
    expect(d.answer('അമ്പത് ഇല'), contains('ഇലയ്ക്ക്'));
    final reply = d.answer('രണ്ട് രൂപ');
    expect(reply, contains('₹5 മിച്ചം'));
    expect(reply, contains('₹5 നഷ്ടം'));
    expect(reply, contains('₹1.90'));
    expect(d.extraPrompt, isNull);
  });
  test('fish remains conditional and projected loss is explicit', () {
    final d = dialogue(() => 'paddy', initial: ExtraKind.riceFish);
    expect(d.opening(), contains('lost rice'));
    expect(d.answer('10000'), contains('kilos of fish'));
    expect(d.answer('40 kg'), contains('per kilo of fish'));
    final reply = d.answer('200 per kilo');
    expect(reply, contains('₹2000 loss'));
    expect(reply, contains('₹250 per kilo'));
    expect(reply, contains('before stocking'));
    d.answer('check extra income');
    d.clear();
    expect(d.extraPrompt, isNull);
  });
  testWidgets(
      'small Malayalam screen has voice access and editable outcome buttons',
      (tester) async {
    ExtraKind? checked;
    ExtraResult? result;
    String? spoken;
    await tester.pumpWidget(MaterialApp(
        home: Scaffold(
            body: MediaQuery(
                data: const MediaQueryData(textScaler: TextScaler.linear(1.65)),
                child: SingleChildScrollView(
                    child: SizedBox(
                        width: 300,
                        child: ExtraIncomeCard(
                            ideas: ideas('banana', ml: true),
                            ml: true,
                            listen: (s) => spoken = s,
                            check: (k) => checked = k,
                            record: (_, v) => result = v)))))));
    await tester.tap(find.byIcon(Icons.volume_up));
    expect(spoken, contains('വാഴയില'));
    final details = find.byKey(const PageStorageKey<String>('extra-details'));
    await tester.ensureVisible(details);
    await tester.pumpAndSettle();
    await tester.tap(details);
    await tester.pumpAndSettle();
    for (final key in ['try-leaves', 'record-leaves', 'leaves-noBuyer']) {
      final button = find.byKey(key.startsWith('record-')
          ? PageStorageKey<String>(key)
          : ValueKey(key));
      await tester.ensureVisible(button);
      await tester.pumpAndSettle();
      await tester.tap(button);
      await tester.pumpAndSettle();
    }
    expect(checked, ExtraKind.leaves);
    expect(result, ExtraResult.noBuyer);
    expect(tester.takeException(), isNull);
  });
}
