import 'package:agrikey/screens/all_services_screen.dart';
import 'package:agrikey/utils/farm_tool.dart';
import 'dart:convert';
import 'package:agrikey/screens/ai_assistant_screen.dart';
import 'package:agrikey/services/tts_service.dart';
import 'package:agrikey/utils/crop_guide.dart';
import 'package:agrikey/widgets/farm_voice.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  testWidgets(
      'services keep a shared row height and stay accessible with large text',
      (tester) async {
    for (final scale in [1.0, 1.5, 2.0]) {
      await tester.pumpWidget(MaterialApp(
          home: MediaQuery(
              data: MediaQueryData(textScaler: TextScaler.linear(scale)),
              child: Scaffold(
                  body: SingleChildScrollView(
                      child: SizedBox(
                          width: 385,
                          child: FarmTiles(FarmTool.values, open: (_) {})))))));
      expect(tester.takeException(), isNull);
      expect(find.byType(InkWell), findsNWidgets(FarmTool.values.length));
      if (scale == 1) {
        expect(tester.getSize(find.byType(InkWell).at(0)).height,
            tester.getSize(find.byType(InkWell).at(1)).height);
      }
    }
  });

  test('every service label opens its destination, questions stay in chat', () {
    for (final tool in FarmTool.values) {
      expect(FarmTool.requested('Open ${tool.en}'), tool);
      expect(FarmTool.requested('${tool.ml} കാണിക്കൂ'), tool);
    }
    expect(FarmTool.requested("Where's my field?"), FarmTool.map);
    expect(FarmTool.requested("Can you show me my orders?"), FarmTool.orders);
    expect(FarmTool.requested("എന്റെ ഓർഡറുകൾ കാണിക്കൂ"), FarmTool.orders);
    expect(FarmTool.requested("Will rain affect my crops?"), isNull);
    expect(FarmTool.requested("How much profit can I make?"), isNull);
    expect(FarmTool.requested("വാഴയ്ക്ക് എത്ര വില കിട്ടും?"), isNull);
  });
  testWidgets(
      'voice conversation follows speech, crop changes, topic changes and pause',
      (tester) async {
    const channel = MethodChannel('plugin.csdcorp.com/speech_to_text');
    const tts = MethodChannel('flutter_tts');
    final messenger = tester.binding.defaultBinaryMessenger;
    final spoken = <String>[];
    final calls = <Map>[];
    var listens = 0;
    var allowed = false;
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    final muted = TTSService.isMuted;
    TTSService.isMuted = false;
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == 'listen') listens++;
      if (call.method == 'initialize') return allowed;
      return true;
    });
    messenger.setMockMethodCallHandler(tts, (call) async {
      if (call.method == 'speak') spoken.add(call.arguments.toString());
      return 1;
    });
    addTearDown(() {
      TTSService.isMuted = muted;
      messenger.setMockMethodCallHandler(channel, null);
      messenger.setMockMethodCallHandler(tts, null);
    });
    final opened = <FarmTool>[];
    final client = MockClient((req) async {
      calls.add(jsonDecode(utf8.decode(req.bodyBytes)) as Map);
      return http.Response(
          jsonEncode({
            'answer': calls.length == 1
                ? 'One plant or several?'
                : 'Which leaves changed first?'
          }),
          200);
    });
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            home: AIAssistantScreen(
                client: client,
                onTool: (tool) async {
                  opened.add(tool);
                },
                voiceFirst: true,
                plantedCrop: 'Paddy',
                fieldGuide: () => CropGuide(const [
                      CropGuideItem('Banana', null, 'Check water.'),
                      CropGuideItem('Paddy', null, 'Check soil.')
                    ], false, 0),
                checkSoil: () async => 'Check the mapped estimate.'))));
    await tester.pumpAndSettle();
    expect(find.byIcon(Icons.settings), findsOneWidget);
    allowed = true;
    await tester.tap(find.byType(IconButton).at(3));
    await tester.pumpAndSettle();
    expect(listens, 1);
    Future<void> say(String words, {int type = 2}) async {
      final packet = jsonEncode({
        'alternates': [
          {'recognizedWords': words, 'confidence': 0.93}
        ],
        'resultType': type
      });
      await messenger.handlePlatformMessage(
          channel.name,
          const StandardMethodCodec()
              .encodeMethodCall(MethodCall('textRecognition', packet)),
          (_) {});
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 150));
    }

    await say('what should', type: 0);
    expect(find.text('what should'), findsOneWidget);
    await say('what should i plant');
    expect(find.textContaining('Check water.'), findsOneWidget);
    await say('അടുത്ത വിള');
    expect(find.textContaining('Check soil.'), findsOneWidget);
    await say('check my soil');
    expect(find.textContaining('mapped estimate'), findsOneWidget);
    await say('My leaves are yellow');
    await say('Several');
    expect(calls.length, 2);
    expect(calls.last['voice_mode'], true);
    expect(calls.last['planted_crop'], 'Paddy');
    expect(calls.last['history'].last['text'], 'One plant or several?');
    expect(spoken.last, contains('Which leaves'));
    expect(listens, 6);
    await say('stop');
    expect(tester.widget<FarmVoice>(find.byType(FarmVoice)).phase,
        VoicePhase.paused);
    tester.widget<FarmVoice>(find.byType(FarmVoice)).toggle();
    await tester.pumpAndSettle();
    await say('എന്റെ ഓർഡറുകൾ കാണിക്കൂ');
    expect(opened, [FarmTool.orders]);
    expect(calls.length, 2);
    expect(tester.widget<FarmVoice>(find.byType(FarmVoice)).phase,
        VoicePhase.paused);
    tester.widget<FarmVoice>(find.byType(FarmVoice)).tools!();
    await tester.pump();
    expect(opened.last, FarmTool.services);
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 46));
  });
  testWidgets('large Malayalam captions fit narrow screens', (tester) async {
    tester.view.physicalSize = const Size(320, 550);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(MaterialApp(
        home: MediaQuery(
            data: const MediaQueryData(
                size: Size(320, 550), textScaler: TextScaler.linear(2)),
            child: FarmVoice(
                ml: true,
                phase: VoicePhase.listening,
                caption: 'നമുക്ക് സംസാരിക്കാം. ' * 20,
                place: 'Palakkad',
                toggle: () {},
                close: () {},
                chat: () {}))));
    expect(tester.takeException(), isNull);
    expect(find.byIcon(Icons.call_end_rounded), findsOneWidget);
  });
}
