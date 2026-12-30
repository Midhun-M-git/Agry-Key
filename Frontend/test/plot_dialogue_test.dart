import 'package:agrikey/services/market_service.dart';
import 'package:agrikey/utils/plot_dialogue.dart';
import 'package:agrikey/utils/farm_income.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('a second crop uses its own costs and never redirects a pending bid',
      () {
    var available = true;
    final d = PlotDialogue(
        () => (
              planted: null,
              suggested: 'Groundnut',
              summary: '',
              reason: null,
              rain: null,
              price: null
            ),
        false,
        survey: (crop) => available && crop == 'paddy'
            ? const SurveyMargin('Palakkad', 2000, 3000, 1500,
                saleKg: 100, harvests: 3)
            : null,
        offer: (_) => fail('Do not transfer the bid to groundnut'));
    expect(d.answer('what about paddy?'), contains('3 harvests'));
    expect(d.answer('30 per quintal'), contains('per kilo of paddy'));
    expect(d.answer('twenty rupees'), contains('₹1000 loss'));
    expect(d.answer('what if I get 40 per kilo?'), contains('₹1000 left'));
    expect(d.awaitingOffer, isFalse);
    expect(d.answer('നെല്ലിന്റെ ലാഭം'), contains('paddy'));
    available = false;
    expect(d.answer('20'), contains('selected crop'));
    expect(d.awaitingOffer, isFalse);
  });
  test('short reasons can be continued without repeating the first part', () {
    final d = PlotDialogue(
        () => (
              planted: null,
              suggested: 'Paddy',
              summary: 'Paddy is an option.',
              reason:
                  'Check water. Estimated pH is 5.8. Confirm this in a lab.',
              rain: null,
              price: null
            ),
        false);
    expect(d.answer('how many workers are on my farm?'), isNull);
    d.answer('my farm');
    expect(d.answer('yes'), contains('5.8'));
    expect(d.answer('more'), 'Confirm this in a lab.');
    expect(d.awaitingAnswer, isFalse);
  });
  PlotVoiceData plot() => (
        planted: null,
        suggested: 'Banana',
        summary: 'Consider banana. Profit uncertain.',
        reason: 'This field has suitable temperature.',
        rain: null,
        price: 'Forecast range ₹25–30/kg.'
      );
  test('a buyer quote is local, unit specific and may follow a profit question',
      () {
    final d = PlotDialogue(plot, false,
        canCheckOffer: () => true, offer: (price) => 'local $price');
    expect(d.answer('my farm'), contains('per kilo'));
    expect(d.answer('thirty-five rupees'), 'local 35.0');
    expect(d.answer('കിലോയ്ക്ക് മുപ്പത് രൂപ'), 'local 30.0');
    expect(d.answer('profit'), contains('per kilo'));
    expect(d.answer("don't know"), contains('two buyers'));
    expect(d.awaitingOffer, isFalse);
    expect(PlotDialogue.mayContainPrice('thirty per kilo'), isTrue);
    expect(PlotDialogue.mayContainPrice('കിലോയ്ക്ക് മുപ്പത് രൂപ'), isTrue);
    expect(d.answer('profit'), contains('per kilo'));
    expect(d.awaitingAnswer, isFalse);
    expect(d.awaitingOffer, isTrue);
    expect(d.answer('30.50'), 'local 30.5');
    expect(d.awaitingOffer, isFalse);
    expect(d.answer('30'), isNull);
    for (final words in [
      '₹30/kg',
      'buyer offers 30 per kg',
      'what if i get 30 rupees per kilo?',
      'കിലോയ്ക്ക് ൩൦ രൂപ',
      'kilokku 30 rupa'
    ]) {
      expect(d.answer(words), 'local 30.0', reason: words);
    }
    for (final words in [
      '-20/kg',
      '0 per kg',
      '1,5/kg',
      '20.123 per kg',
      '30 to 50 per kilo',
      '300 per quintal'
    ]) {
      expect(d.answer(words), contains('per kilo'), reason: words);
    }
    d.clear();
    expect(d.awaitingOffer, isFalse);
    expect(d.answer('300 per quintal'), isNull);
  });
  test('an offer cannot transfer to a different crop or a standing crop', () {
    var name = 'Paddy';
    String? planted;
    final d = PlotDialogue(
        () => (
              planted: planted,
              suggested: name,
              summary: '',
              reason: null,
              rain: null,
              price: null
            ),
        true,
        canCheckOffer: () => true,
        offer: (_) => fail('unexpected price'));
    expect(d.answer('ലാഭം'), contains('കിലോ'));
    name = 'Banana';
    expect(d.answer('30'), contains('വിള'));
    planted = 'Banana';
    expect(d.answer('30/kg'), isNull);
    expect(d.answer('profit'), contains('വാങ്ങുന്നയാൾ'));
  });
  test('field questions and alternatives stay local and use live options', () {
    final d = PlotDialogue(plot, false,
        options: () =>
            (profit: 'No verified net.', alternative: 'Check groundnut.'));
    expect(d.answer('Which crop is best?'), contains('banana'));
    expect(d.shortFollowUp('ലാഭം'), isTrue);
    expect(d.answer('ലാഭം'), 'No verified net.');
    expect(d.answer('vere vila'), 'Check groundnut.');
    expect(d.answer('yes'), isNull);
  });
  test('why and short responses belong to this conversation only', () {
    final d = PlotDialogue(plot, false);
    expect(d.answer('yes'), isNull);
    expect(
        d.answer('ente krishi enghne pokunnu enik labham indakan vazhi entha'),
        contains('Profit uncertain'));
    expect(d.answer('yes'), contains('temperature'));
    expect(d.answer('yes'), isNull);
    expect(d.answer('will it rain?'), contains('don’t have'));
    d.answer('my farm');
    d.clear();
    expect(d.answer('yes'), isNull);
  });
  test('today and forecast use distinct evidence', () async {
    final d = PlotDialogue(plot, false, quote: (name) async => null);
    expect(
        await d.resolve(d.answer('price today')!), contains('couldn’t verify'));
    expect(d.answer('price'), contains('Forecast range'));
    final today = MarketPrice.indiaTime(DateTime.now())
        .toIso8601String()
        .split('T')
        .first;
    MarketPrice row(String crop, String day) => MarketPrice(
        crop: crop,
        unit: 'quintal',
        price: 2500,
        mandi: 'Palakkad',
        source: 'Agmarknet',
        observationDate: day,
        isLive: true);
    expect(
        verifiedQuote(
            [row('Rice', today), row('Paddy', '2020-01-01')], 'Paddy', false),
        isNull);
    expect(verifiedQuote([row('Paddy', today)], 'Paddy', false),
        contains('25 rupees per kilogram'));
  });
  test('ignore loudspeaker fragments without dropping a correction', () {
    expect(replyEcho('മഴയുടെ കാര്യം നോക്കട്ടേ?', 'മഴയുടെ കാര്യം'), isTrue);
    expect(replyEcho('മഴയുടെ കാര്യം നോക്കട്ടേ?', 'വില പറയൂ'), isFalse);
    expect(replyEcho('Farm prices', 'no'), isFalse);
  });
}
