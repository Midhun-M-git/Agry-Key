import 'package:agrikey/i18n/translations.dart';
import 'package:agrikey/services/market_service.dart';
import 'package:agrikey/services/mic_turn.dart';
import 'package:agrikey/utils/indic_digits.dart';
import 'package:agrikey/utils/plot_dialogue.dart';
import 'package:agrikey/utils/spoken_phone.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:speech_to_text/speech_recognition_error.dart';
import 'package:speech_to_text/speech_to_text.dart';

void main() {
  test(
      'all configured language names, codes and locale tags resolve consistently',
      () {
    for (final language in supportedLanguages) {
      for (final key in [
        language.code,
        language.englishName,
        language.speechLocale.replaceAll('_', '-')
      ]) {
        expect(MicTurn.localeFor(key), language.speechLocale, reason: key);
      }
    }
  });
  testWidgets(
      'a late final result can supersede no match, permission errors are immediate',
      (tester) async {
    final speech = SpeechToText();
    final ended = <String?>[];
    final first = MicTurn()..bind(speech, ended.add);
    speech.errorListener!(SpeechRecognitionError('error_no_match', false));
    await tester.pump(const Duration(milliseconds: 400));
    expect(first.active, isTrue);
    first.close();
    final next = MicTurn()..bind(speech, ended.add);
    await tester.pump(const Duration(seconds: 1));
    expect(ended, isEmpty);
    speech.errorListener!(SpeechRecognitionError('error_permission', true));
    expect(next.active, isFalse);
    expect(ended, ['error_permission']);
    MicTurn().bind(speech, ended.add);
    speech
        .errorListener!(SpeechRecognitionError('error_speech_timeout', false));
    await tester.pump(const Duration(seconds: 1));
    expect(ended.last, 'error_speech_timeout');
  });
  test('local price turns normalize Indian scripts and protect against echo',
      () {
    expect(normalizeIndicDigits('₹१२.५० / કિલો'), '₹12.50 / કિલો');
    expect(spokenMobile('৯৮৭৬৫৪৩২১০'), '9876543210');
    expect(spokenMobile('۹۸۷۶۵۴۳۲۱۰'), '9876543210');
    expect(spokenMobile('೯೮೭೬೫೪೩೨೧೦'), '9876543210');
    expect(replyEcho('Ask for ₹42.50/kg.', '42 point 5 rupees per kilogram'),
        isTrue);
    expect(replyEcho('₹42.50/kg', '₹45/kg'), isFalse);
    expect(replyEcho('Please stop', 'stop'), isFalse);
    expect(stopVoice('रुको!'), isTrue);
    expect(stopVoice('how do I stop pests?'), isFalse);
    expect(PlotDialogue.mayContainPrice('৪৫'), isTrue);
  });
  test(
      'an unavailable price invites a private offer and accepts a single figure',
      () async {
    final d = PlotDialogue(
        () => (
              planted: null,
              suggested: 'Paddy',
              summary: '',
              reason: null,
              price: null,
              rain: null
            ),
        false,
        quote: (_) async => null,
        canCheckOffer: () => true,
        offer: (rate) => 'local $rate');
    expect(await d.resolve(d.answer('price today')!),
        contains('per kilo of Paddy'));
    expect(d.answer('४२.५०'), 'local 42.5');
    final fallback = d.answer('price today')!;
    final pending = d.resolve(fallback);
    d.clear();
    await pending;
    expect(d.awaitingOffer, isFalse);
  });
  test('only validated district matches can be heard as recent references', () {
    final now = DateTime.now();
    final india = MarketPrice.indiaTime(now);
    String day(int age) =>
        india.subtract(Duration(days: age)).toIso8601String().split('T').first;
    MarketPrice row(String name, int age,
            {String district = 'Palakkad',
            String source = 'Agmarknet',
            bool valid = true}) =>
        MarketPrice(
            crop: name,
            unit: 'quintal',
            price: 4250,
            source: source,
            validated: valid,
            district: district,
            state: 'Kerala',
            mandi: 'Market A',
            observationDate: day(age));
    String? speak(List<MarketPrice> rows, String crop) =>
        localMarketReply(rows, crop, 'Kerala', 'Palakkad', false, now);
    final paddy =
        speak([row('Paddy', 6), row('Paddy (Dhan) Common', 1)], 'Paddy');
    expect(paddy, contains('Reference price'));
    expect(paddy, contains(day(1)));
    expect(paddy, contains('42.50 rupees'));
    expect(speak([row('Cassava / Tapioca', 2)], 'Tapioca'), isNotNull);
    expect(
        speak([
          row('Rice', 0),
          row('Paddy', 0, district: 'Thrissur'),
          row('Paddy', 8),
          row('Paddy', -1),
          row('Paddy', 1, valid: false),
          row('Paddy', 1, source: 'Agmarknet demo')
        ], 'Paddy'),
        isNull);
    expect(speak([row('Banana (Green)', 1)], 'Banana'), isNull);
  });
}
