import 'dart:convert';
import 'package:agrikey/screens/ai_assistant_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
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
