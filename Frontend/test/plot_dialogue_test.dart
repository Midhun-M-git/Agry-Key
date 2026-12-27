import 'package:agrikey/services/market_service.dart';
import 'package:agrikey/utils/plot_dialogue.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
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
