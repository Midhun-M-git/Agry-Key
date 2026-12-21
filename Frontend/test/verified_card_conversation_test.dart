import 'package:agrikey/screens/ai_assistant_screen.dart';
import 'package:agrikey/services/tts_service.dart';
import 'package:agrikey/utils/crop_brief.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  const card = CropBrief(
      name: 'Banana',
      ml: false,
      leading: false,
      cost: 6000,
      earnings: 10000,
      downside: -800,
      investment: 5500);
  test('fixed estimate does not answer changed inputs with the original profit',
      () {
    final chat = FarmConversation(card);
    for (final question in [
      'What profit if the price drops 20%?',
      'extra costs ₹2,000',
      'How much profit with lower yield?'
    ]) {
      expect(chat.answer(question), contains('can’t recalculate'));
      expect(chat.answer(question), isNot(contains('₹10,000')));
    }
    expect(chat.answer('Cost'), contains('including selling costs'));
    expect(chat.answer('My budget is ₹500'), contains('₹5,500'));
    expect(chat.answer('My budget is ₹500'), contains('₹6,000'));
    expect(chat.answer('Can I make a loss?'), contains('lose ₹800'));
    expect(chat.answer('Profit'), contains('₹10,000'));
  });

  test('Malayalam answers distinguish missing investment from recorded costs',
      () {
    const ml = CropBrief(
        name: 'വാഴ', ml: true, leading: false, cost: 6000, earnings: 10000);
    expect(ml.reply('വില കുറഞ്ഞാൽ എത്ര ലാഭം കിട്ടും?'),
        contains('കണക്കാക്കാൻ കഴിയില്ല'));
    expect(ml.reply('അധിക ചെലവ് 500'), contains('ഒരിക്കൽ മാത്രം'));
    expect(ml.reply('എന്റെ ബജറ്റ് 500 രൂപ'),
        contains('പ്രത്യേകം കണക്കാക്കിയിട്ടില്ല'));
    expect(ml.reply('ചെലവ്'), contains('വിൽപ്പനച്ചെലവ്'));
  });

  testWidgets(
      'styled answers and budget questions stay local on verified cards',
      (tester) async {
    final muted = TTSService.isMuted;
    TTSService.isMuted = true;
    addTearDown(() => TTSService.isMuted = muted);
    var requests = 0;
    final client = MockClient((_) async {
      requests++;
      return http.Response('{}', 500);
    });
    await tester.pumpWidget(ProviderScope(
        child:
            MaterialApp(home: AIAssistantScreen(client: client, brief: card))));
    Future<void> ask(String text) async {
      await tester.enterText(find.byType(TextField), text);
      await tester.tap(find.byIcon(Icons.send));
      await tester.pumpAndSettle();
    }

    await ask('In detail, what profit with lower yield?');
    expect(find.textContaining('can’t recalculate'), findsOneWidget);
    await ask('Short answer, profit on my budget?');
    expect(find.textContaining('₹5,500'), findsOneWidget);
    expect(requests, 0);
  });
}
