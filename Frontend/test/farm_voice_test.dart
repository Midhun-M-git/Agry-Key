import 'package:agrikey/screens/all_services_screen.dart';
import 'package:agrikey/utils/farm_tool.dart';
import 'package:agrikey/core/app_state.dart' show LocationState;
import 'package:agrikey/services/market_service.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:agrikey/utils/plot_dialogue.dart';
import 'dart:convert';
import 'dart:async';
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
    Completer<void>? holding;
    final calls = <Map>[];
    var offlineListen = false;
    var listens = 0;
    var allowed = false;
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    final muted = TTSService.isMuted;
    TTSService.isMuted = false;
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == 'listen') {
        listens++;
        offlineListen = call.arguments['onDevice'] == true;
      }
      if (call.method == 'initialize') return allowed;
      return true;
    });
    messenger.setMockMethodCallHandler(tts, (call) async {
      if (call.method == 'isLanguageAvailable') return true;
      if (call.method == 'speak') {
        spoken.add(call.arguments.toString());
        if (holding != null) await holding.future;
      }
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
    tester.widget<FarmVoice>(find.byType(FarmVoice)).toggle();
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
    const question =
        'ente krishi enghne pokunnu enik labham indakan vazhi entha';
    await say(question, type: 0);
    await say('');
    expect(calls.length, 3);
    expect(calls.last['question'], question);
    const ml = 'എന്റെ കൃഷി എങ്ങനെ പോകുന്നു എനിക്ക് ലാഭം ഉണ്ടാക്കാൻ വഴി എന്താ';
    await say(ml, type: 0);
    await messenger.handlePlatformMessage(
        channel.name,
        const StandardMethodCodec()
            .encodeMethodCall(const MethodCall('notifyStatus', 'notListening')),
        (_) {});
    await tester.pump(const Duration(seconds: 1));
    await tester.pump(const Duration(milliseconds: 150));
    expect(calls.length, 4);
    expect(calls.last['question'], ml);
    await say('വില താരതമ്യം ചെയ്യാം');
    expect(spoken.last, contains('ആദ്യ വാങ്ങുന്നയാൾ'));
    await say('10,000');
    await say('500');
    await say('൯൮൦൦ രൂപ');
    await say('പൂജ്യം');
    expect(spoken.last, contains('രണ്ടാമത്തേതിൽ 300 രൂപ കൂടുതൽ'));
    expect(spoken.last, contains('കൃഷിച്ചെലവ്'));
    expect(calls.length, 4);
    await say('stop');
    expect(tester.widget<FarmVoice>(find.byType(FarmVoice)).phase,
        VoicePhase.paused);
    tester.widget<FarmVoice>(find.byType(FarmVoice)).toggle();
    await tester.pumpAndSettle();
    await say('എന്റെ ഓർഡറുകൾ കാണിക്കൂ');
    expect(opened, [FarmTool.orders]);
    expect(calls.length, 4);
    expect(tester.widget<FarmVoice>(find.byType(FarmVoice)).phase,
        VoicePhase.paused);
    tester.widget<FarmVoice>(find.byType(FarmVoice)).tools!();
    await tester.pump();
    expect(opened.last, FarmTool.services);
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            home: AIAssistantScreen(
                client: client,
                voiceFirst: true,
                fieldStatus: () => 'മണ്ണിന്റെ വിവരം കിട്ടിയില്ല.'))));
    await tester.pumpAndSettle();
    await say(question);
    expect(spoken.last, contains('മണ്ണിന്റെ വിവരം കിട്ടിയില്ല'));
    expect(spoken.last, contains('വില താരതമ്യം ചെയ്യാം'));
    await say(ml);
    expect(spoken.last, contains('വില താരതമ്യം ചെയ്യാം'));
    await say('calculate profit');
    await say('12000');
    await say('500');
    await say('22');
    expect(spoken.last, contains('1000 രൂപ നഷ്ടം'));
    expect(spoken.last, contains('24 രൂപ'));
    expect(calls.length, 4);
    await tester.pumpWidget(const SizedBox());
    String? price;
    var quoteCalls = 0;
    final dialogue = PlotDialogue(
        () => (
              planted: 'Paddy',
              suggested: null,
              summary: '',
              rain: 'Rain tomorrow',
              price: price,
              reason: null
            ),
        true, quote: (name) async {
      quoteCalls++;
      return 'external';
    });
    await tester.pumpWidget(ProviderScope(
        child: MaterialApp(
            home: AIAssistantScreen(
      client: client,
      voiceFirst: true,
      voiceLocation: const LocationState(state: 'Kerala', district: 'Palakkad'),
      plotDialogue: dialogue,
      startReview: true,
    ))));
    await tester.pumpAndSettle();
    expect(spoken.last, contains('മില്ലിൽ'));
    final firstListen = listens;
    await say('അതെ');
    expect(spoken.last, contains('ഉറപ്പില്ല'));
    expect(listens, greaterThan(firstListen));
    await tester.tap(find.byKey(const Key('voice-yes')));
    await tester.pumpAndSettle();
    expect(spoken.last, contains('ആദ്യ വാങ്ങുന്നയാൾ'));
    for (final input in ['10000', '1000', '9500', '100']) {
      await say(input);
    }
    expect(spoken.last, contains('400 രൂപ കൂടുതൽ'));
    expect(calls.length, 4);
    await say(question);
    expect(spoken.last, contains('മില്ലിൽ'));
    price = 'verified price range';
    await say('വേണം', type: 0);
    await messenger.handlePlatformMessage(
        channel.name,
        const StandardMethodCodec()
            .encodeMethodCall(const MethodCall('notifyStatus', 'notListening')),
        (_) {});
    await tester.pump(const Duration(seconds: 1));
    await tester.pumpAndSettle();
    expect(spoken.last, contains('verified price range'));
    await say('മഴ പെയ്യുമോ');
    expect(spoken.last, contains('Rain tomorrow'));
    await say(question);
    await tester.tap(find.byKey(const Key('voice-yes')));
    await tester.pumpAndSettle();
    expect(spoken.last, contains('verified price range'));
    holding = Completer<void>();
    await say(question);
    final speaking = tester.widget<FarmVoice>(find.byType(FarmVoice));
    expect(speaking.phase, VoicePhase.speaking);
    speaking.toggle();
    await tester.pump();
    final afterInterrupt = listens;
    holding.complete();
    holding = null;
    await tester.pump();
    expect(listens, afterInterrupt);
    expect(tester.widget<FarmVoice>(find.byType(FarmVoice)).phase,
        VoicePhase.listening);
    await say('അതെ');
    expect(spoken.last, contains('verified price range'));
    expect(calls.length, 4);
    await say('stop');
    expect(tester.widget<FarmVoice>(find.byType(FarmVoice)).phase,
        VoicePhase.paused);
    tester.widget<FarmVoice>(find.byType(FarmVoice)).toggle();
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('voice-mode')));
    await tester.pumpAndSettle();
    expect(tester.widget<FarmVoice>(find.byType(FarmVoice)).offline, isTrue);
    tester.widget<FarmVoice>(find.byType(FarmVoice)).toggle();
    await tester.pumpAndSettle();
    expect(offlineListen, isTrue);
    SharedPreferences.setMockInitialValues({});
    await DistrictPriceCache.write('Kerala', 'Palakkad', [
      {
        'crop': 'Banana',
        'mandi': 'Palakkad',
        'price': 4250,
        'unit': 'quintal',
        'state': 'Kerala',
        'district': 'Palakkad',
        'official_source': 'AGMARKNET',
        'validation_status': 'VALID',
        'observation_date': MarketPrice.indiaTime(DateTime.now())
            .toIso8601String()
            .split('T')
            .first
      }
    ]);
    await say('വിപണി വിവരം');
    expect(spoken.last, contains('Banana'));
    await say('വാഴ');
    expect(spoken.last, contains('42.50 രൂപ'));
    await say('നൂറ് കിലോ');
    expect(spoken.last, contains('4250.00'));
    await say('വണ്ടിക്കൂലി ഇരുനൂറ് രൂപ');
    expect(spoken.last, contains('4050.00'));
    expect(calls.length, 4);
    await say('മഴ വരുമോ');
    expect(spoken.last, contains('Rain tomorrow'));
    await say('unknown question about mango leaves');
    expect(spoken.last, contains('ഓഫ്‌ലൈനിൽ'));
    await say('innathe vila ethra');
    expect(spoken.last, contains('ഓഫ്‌ലൈനിൽ'));
    expect(quoteCalls, 0);
    expect(calls.length, 4);
    await say('compare offers');
    await say('10000');
    tester.widget<FarmVoice>(find.byType(FarmVoice)).chat();
    await tester.pumpAndSettle();
    for (final input in ['1000', '9500', '100']) {
      await tester.enterText(find.byType(TextField).last, input);
      await tester.tap(find.byIcon(Icons.send));
      await tester.pumpAndSettle();
    }
    expect(find.textContaining('400 രൂപ കൂടുതൽ'), findsWidgets);
    expect(calls.length, 4);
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
