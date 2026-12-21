import 'package:agrikey/utils/crop_brief.dart';
import 'package:agrikey/utils/reply_style.dart';
import 'package:agrikey/services/tts_service.dart';
import 'dart:convert';
import 'package:agrikey/screens/ai_assistant_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  test('speech style is separate from a new question or price scenario', () {
    expect(ReplyStyle.estimateQuestion('How much will I earn?'), isTrue);
    expect(ReplyStyle.estimateQuestion('Profit if price falls?'), isFalse);
    expect(ReplyStyle.restatesLast('Please explain that in detail'), isTrue);
    expect(ReplyStyle.restatesLast('Tell me more about fertilizer'), isFalse);
    expect(ReplyStyle.restatesLast('ചുരുക്കി പറയൂ'), isTrue);
    expect(ReplyStyle.requested('വിശദമായി പറയൂ'), ReplyStyle.detail);
  });
  testWidgets('spoken length changes keep the same plot figures locally',
      (tester) async {
    final muted = TTSService.isMuted;
    TTSService.isMuted = true;
    addTearDown(() => TTSService.isMuted = muted);
    const brief = CropBrief(
        name: 'Banana', ml: false, leading: true, cost: 6000, earnings: 10000);
    await tester.pumpWidget(const ProviderScope(
        child: MaterialApp(home: AIAssistantScreen(brief: brief))));
    Future<void> ask(String text) async {
      await tester.enterText(find.byType(TextField), text);
      await tester.tap(find.byIcon(Icons.send));
      await tester.pumpAndSettle();
    }

    await ask('Please explain that in detail');
    expect(find.textContaining('₹16,000 in sales'), findsOneWidget);
    await ask('Keep it short');
    expect(
        find.text(
            'Banana could leave you with ₹10,000 left. Cycle length unknown. Downside estimate unavailable.'),
        findsOneWidget);
  });

  test('casual greetings and a request for simpler language stay local', () {
    final chat = FarmConversation(const CropBrief(
        name: 'Banana',
        ml: false,
        leading: true,
        cost: 74374,
        earnings: 109110));
    expect(chat.answer('Hey!'), contains('Banana'));
    expect(chat.answer('what do you mean?'), contains('₹1,09,110'));
    expect(chat.answer('thanks'), contains('welcome'));
  });

  test('reject placeholders, echoes and broken chat output', () {
    for (final value in [
      null,
      '',
      'None',
      'NULL.',
      'N/A',
      'undefined',
      '???',
      '<html>',
      {},
      'my question?'
    ]) {
      expect(usableChatReply(value, 'my question'), isFalse);
    }
    expect(usableChatReply('ഏത് വിളയാണ്?', 'hello'), isTrue);
  });

  testWidgets('empty provider output prompts a useful follow-up',
      (tester) async {
    const brief = CropBrief(
        name: 'Banana',
        ml: false,
        leading: true,
        cost: 74374,
        earnings: 109110);
    final muted = TTSService.isMuted;
    TTSService.isMuted = true;
    addTearDown(() => TTSService.isMuted = muted);
    final client =
        MockClient((_) async => http.Response('{"answer":null}', 200));
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            home: AIAssistantScreen(client: client, brief: brief))));
    await tester.enterText(find.byType(TextField), 'Can we talk about that?');
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(find.textContaining('For Banana, do you mean'), findsOneWidget);
    expect(find.text('null'), findsNothing);
  });

  testWidgets(
      'farm chat answers cost from the card and keeps context for follow-ups',
      (tester) async {
    final muted = TTSService.isMuted;
    TTSService.isMuted = true;
    addTearDown(() => TTSService.isMuted = muted);
    const brief = CropBrief(
        name: 'Banana',
        ml: false,
        leading: true,
        cost: 74374,
        earnings: 109110);
    final requests = <Map>[];
    final client = MockClient((request) async {
      requests.add(jsonDecode(request.body) as Map);
      return http.Response('{"answer":"Check drainage."}', 200);
    });
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            home: AIAssistantScreen(client: client, brief: brief))));
    expect(find.text(brief.intro), findsOneWidget);
    await tester.tap(find.text('Cost'));
    await tester.pumpAndSettle();
    expect(find.textContaining('₹74,374'), findsOneWidget);
    expect(requests, isEmpty);
    await tester.enterText(find.byType(TextField), 'What about drainage?');
    await tester.tap(find.byIcon(Icons.send));
    await tester.pumpAndSettle();
    expect(requests.single['history'].first['text'], brief.intro);
    expect(requests.single.containsKey('planted_crop'), isFalse);
  });

  testWidgets('Follow-ups carry the conversation and clearing removes it',
      (tester) async {
    final requests = <Map>[];
    final client = MockClient((request) async {
      requests.add(jsonDecode(request.body) as Map);
      return http.Response.bytes(
          utf8.encode(jsonEncode({'answer': 'നമസ്കാരം'})), 200);
    });
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            home: AIAssistantScreen(client: client, plantedCrop: 'paddy'))));
    Future<void> send(String question) async {
      await tester.enterText(find.byType(TextField), question);
      await tester.tap(find.byIcon(Icons.send));
      await tester.pumpAndSettle();
    }

    await send('Hello');
    expect(find.text('നമസ്കാരം'), findsOneWidget);
    await send('What next?');
    expect(requests.last['planted_crop'], 'paddy');
    expect(requests.last['history'], [
      {'role': 'user', 'text': 'Hello'},
      {'role': 'assistant', 'text': 'നമസ്കാരം'}
    ]);
    await tester.tap(find.byTooltip('Clear chat'));
    await tester.pumpAndSettle();
    await send('Start again');
    expect(requests.last['history'], isEmpty);
  });
}
