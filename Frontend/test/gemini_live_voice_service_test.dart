import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:agrikey/services/gemini_live_voice_service.dart';
import 'package:flutter_test/flutter_test.dart';

class _FakeSessionClient implements LiveSessionClient {
  bool available = true;
  bool shouldFailCreate = false;
  int closedCount = 0;
  Map<String, dynamic> toolReply = {
    'tool_name': 'get_market_prices',
    'read_only': true,
    'result': {'min_price': 4800, 'max_price': 7000, 'unit': 'INR/quintal'},
  };

  @override
  Future<Map<String, dynamic>> getStatus() async => {
        'available': available,
        'reason': available ? 'ready' : 'disabled',
      };

  @override
  Future<LiveVoiceSessionInfo> createSession(String locale) async {
    if (shouldFailCreate) throw Exception('provider down');
    return LiveVoiceSessionInfo(
      sessionId: 'sess-123',
      wsUrl: 'wss://example.invalid/live',
      ephemeralToken: 'auth_tokens/fake-token',
      model: 'gemini-2.5-flash-native-audio',
      locale: locale,
      expiresAt: DateTime.now().toUtc().add(const Duration(minutes: 5)),
    );
  }

  @override
  Future<Map<String, dynamic>> executeTool({
    required String sessionId,
    required String toolName,
    required Map<String, dynamic> arguments,
  }) async {
    return toolReply;
  }

  @override
  Future<void> closeSession(String sessionId) async {
    closedCount++;
  }
}

class _FakeTransport implements LiveVoiceTransport {
  final StreamController<Map<String, dynamic>> controller =
      StreamController<Map<String, dynamic>>.broadcast();
  final List<Uint8List> sentFrames = [];
  final List<Map<String, dynamic>> toolResponses = [];
  int interruptCount = 0;
  int closeCount = 0;

  @override
  Stream<Map<String, dynamic>> get messages => controller.stream;

  @override
  Future<void> connect(LiveVoiceSessionInfo session) async {}

  @override
  Future<void> sendAudioFrame(Uint8List pcm16kFrame) async {
    sentFrames.add(pcm16kFrame);
  }

  @override
  Future<void> sendToolResponse(
    String callId,
    String name,
    Map<String, dynamic> result,
  ) async {
    toolResponses.add({'id': callId, 'name': name, 'result': result});
  }

  @override
  Future<void> sendInterrupt() async {
    interruptCount++;
  }

  @override
  Future<void> close() async {
    closeCount++;
  }
}

class _FakePlayer implements LiveAudioPlayer {
  @override
  bool get isSupported => true;

  int chunksPlayed = 0;
  int clearedCount = 0;
  int stopCount = 0;

  @override
  Future<void> start() async {}

  @override
  Future<void> enqueuePcm24k(Uint8List pcmBytes) async {
    chunksPlayed++;
  }

  @override
  Future<void> clearBuffer() async {
    clearedCount++;
  }

  @override
  Future<void> stop() async {
    stopCount++;
  }
}

void main() {
  test('validatePcm16kFrame rejects empty, odd-length, and oversized frames', () {
    expect(() => validatePcm16kFrame(Uint8List(0)), throwsArgumentError);
    expect(() => validatePcm16kFrame(Uint8List(3)), throwsArgumentError);
    expect(
      () => validatePcm16kFrame(Uint8List(kGeminiLiveMaxPcmFrameBytes + 2)),
      throwsArgumentError,
    );
    expect(() => validatePcm16kFrame(Uint8List(640)), returnsNormally);
  });

  test('unsupported locale falls back to standard voice', () async {
    var fellBack = false;
    final controller = GeminiLiveVoiceController(
      sessionClient: _FakeSessionClient(),
      transport: _FakeTransport(),
      audioPlayer: _FakePlayer(),
      requestMicrophonePermission: () async => true,
      onFallbackToStandard: () => fellBack = true,
    );
    final started = await controller.startSession(
      locale: 'fr-FR',
      hasAudioDisclosureConsent: true,
    );
    expect(started, isFalse);
    expect(controller.state, LiveVoiceState.fallbackToStandard);
    expect(fellBack, isTrue);
  });

  test('microphone denial returns error without connecting', () async {
    final transport = _FakeTransport();
    final controller = GeminiLiveVoiceController(
      sessionClient: _FakeSessionClient(),
      transport: transport,
      audioPlayer: _FakePlayer(),
      requestMicrophonePermission: () async => false,
    );
    final started = await controller.startSession(
      locale: 'ml-IN',
      hasAudioDisclosureConsent: true,
    );
    expect(started, isFalse);
    expect(controller.state, LiveVoiceState.error);
    expect(transport.closeCount, 0);
  });

  test('provider failure triggers fallback and cleans up session', () async {
    var fellBack = false;
    final client = _FakeSessionClient()..shouldFailCreate = true;
    final controller = GeminiLiveVoiceController(
      sessionClient: client,
      transport: _FakeTransport(),
      audioPlayer: _FakePlayer(),
      requestMicrophonePermission: () async => true,
      onFallbackToStandard: () => fellBack = true,
    );
    final started = await controller.startSession(
      locale: 'en-IN',
      hasAudioDisclosureConsent: true,
    );
    expect(started, isFalse);
    expect(fellBack, isTrue);
    expect(controller.state, LiveVoiceState.fallbackToStandard);
  });

  test('streams frames, handles partial/final output, barge-in, tool calls, and cleanup', () async {
    final client = _FakeSessionClient();
    final transport = _FakeTransport();
    final player = _FakePlayer();
    final controller = GeminiLiveVoiceController(
      sessionClient: client,
      transport: transport,
      audioPlayer: player,
      requestMicrophonePermission: () async => true,
    );

    final started = await controller.startSession(
      locale: 'ml-IN',
      hasAudioDisclosureConsent: true,
    );
    expect(started, isTrue);
    expect(controller.state, LiveVoiceState.listening);

    await controller.sendAudioFrame(Uint8List(640));
    expect(transport.sentFrames.length, 1);

    controller.toggleMute();
    expect(controller.state, LiveVoiceState.muted);
    await controller.sendAudioFrame(Uint8List(640));
    expect(transport.sentFrames.length, 1);
    controller.toggleMute();

    transport.controller.add({
      'serverContent': {
        'modelTurn': {
          'parts': [
            {'text': 'പാലക്കാട് വാഴ '},
            {
              'inlineData': {
                'mimeType': 'audio/pcm;rate=24000',
                'data': base64Encode(Uint8List(480)),
              },
            },
          ],
        },
      },
    });
    await Future<void>.delayed(Duration.zero);
    expect(player.chunksPlayed, 1);
    expect(controller.state, LiveVoiceState.speaking);

    // Barge-in clears audio buffer
    await controller.interrupt();
    expect(player.clearedCount, 1);
    expect(transport.interruptCount, 1);

    // Turn complete finalizes transcript
    transport.controller.add({
      'serverContent': {
        'modelTurn': {
          'parts': [
            {'text': 'വില 4800-7000.'},
          ],
        },
        'turnComplete': true,
      },
    });
    await Future<void>.delayed(Duration.zero);
    expect(controller.lastFinalTranscript, 'പാലക്കാട് വാഴ വില 4800-7000.');

    // Tool call forwards exact backend result
    transport.controller.add({
      'toolCall': {
        'functionCalls': [
          {
            'id': 'tc-1',
            'name': 'get_market_prices',
            'args': {'crop': 'banana', 'district': 'Palakkad'},
          },
        ],
      },
    });
    await Future<void>.delayed(Duration.zero);
    expect(transport.toolResponses.length, 1);
    expect(transport.toolResponses.first['result'], client.toolReply);

    await controller.stop();
    expect(controller.state, LiveVoiceState.idle);
    expect(client.closedCount, 1);
    expect(transport.closeCount, 1);
    expect(player.stopCount, 1);
  });

  test('default UnavailableLiveAudioPlayer cleanly falls back', () async {
    var fellBack = false;
    final controller = GeminiLiveVoiceController(
      sessionClient: _FakeSessionClient(),
      transport: _FakeTransport(),
      requestMicrophonePermission: () async => true,
      onFallbackToStandard: () => fellBack = true,
    );
    final started = await controller.startSession(
      locale: 'en-IN',
      hasAudioDisclosureConsent: true,
    );
    expect(started, isFalse);
    expect(fellBack, isTrue);
    expect(controller.state, LiveVoiceState.fallbackToStandard);
  });
}
