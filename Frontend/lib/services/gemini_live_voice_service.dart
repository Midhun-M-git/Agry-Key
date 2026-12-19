import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';

import 'api_service.dart';

const int kGeminiLiveInputSampleRateHz = 16000;
const int kGeminiLiveOutputSampleRateHz = 24000;
const int kGeminiLiveMaxPcmFrameBytes = 32000; // ~1s of 16kHz mono PCM16

const Set<String> kGeminiLiveSupportedLocales = {
  'en',
  'en-in',
  'en_in',
  'ml',
  'ml-in',
  'ml_in',
};

enum LiveVoiceState {
  idle,
  checkingAvailability,
  requestingPermission,
  connecting,
  listening,
  speaking,
  interrupted,
  muted,
  error,
  fallbackToStandard,
}

/// Validates a single raw 16-bit signed PCM mono frame before streaming.
void validatePcm16kFrame(
  Uint8List frame, {
  int maxBytes = kGeminiLiveMaxPcmFrameBytes,
}) {
  if (frame.isEmpty) {
    throw ArgumentError('Audio frame must not be empty.');
  }
  if (frame.length.isOdd) {
    throw ArgumentError('PCM16 audio frame length must be even.');
  }
  if (frame.length > maxBytes) {
    throw ArgumentError('Audio frame exceeds maximum allowed size ($maxBytes bytes).');
  }
}

/// Normalizes supported Live API locales or returns null for unsupported ones.
String? normalizeGeminiLiveLocale(String locale) {
  final key = locale.trim().toLowerCase();
  if (!kGeminiLiveSupportedLocales.contains(key)) return null;
  return key.startsWith('ml') ? 'ml-IN' : 'en-IN';
}

class LiveVoiceSessionInfo {
  final String sessionId;
  final String wsUrl;
  final String ephemeralToken;
  final String model;
  final String locale;
  final DateTime expiresAt;
  final int maxFrameBytes;
  final String privacyNotice;

  const LiveVoiceSessionInfo({
    required this.sessionId,
    required this.wsUrl,
    required this.ephemeralToken,
    required this.model,
    required this.locale,
    required this.expiresAt,
    this.maxFrameBytes = kGeminiLiveMaxPcmFrameBytes,
    this.privacyNotice = '',
  });

  factory LiveVoiceSessionInfo.fromJson(Map<String, dynamic> json) {
    final sessionId = (json['session_id'] ?? '').toString();
    final wsUrl = (json['ws_url'] ?? '').toString();
    final token = (json['ephemeral_token'] ?? '').toString();
    if (sessionId.isEmpty || wsUrl.isEmpty || token.isEmpty) {
      throw const FormatException('Invalid live voice session response.');
    }
    return LiveVoiceSessionInfo(
      sessionId: sessionId,
      wsUrl: wsUrl,
      ephemeralToken: token,
      model: (json['model'] ?? '').toString(),
      locale: (json['locale'] ?? 'en-IN').toString(),
      expiresAt: DateTime.tryParse((json['expires_at'] ?? '').toString()) ??
          DateTime.now().toUtc().add(const Duration(minutes: 5)),
      maxFrameBytes: (json['max_frame_bytes'] as num?)?.toInt() ??
          kGeminiLiveMaxPcmFrameBytes,
      privacyNotice: (json['privacy_notice'] ?? '').toString(),
    );
  }
}

abstract class LiveSessionClient {
  Future<Map<String, dynamic>> getStatus();
  Future<LiveVoiceSessionInfo> createSession(String locale);
  Future<Map<String, dynamic>> executeTool({
    required String sessionId,
    required String toolName,
    required Map<String, dynamic> arguments,
  });
  Future<void> closeSession(String sessionId);
}

class ApiLiveSessionClient implements LiveSessionClient {
  @override
  Future<Map<String, dynamic>> getStatus() {
    return ApiService.requestJson(
      method: 'GET',
      endpoint: '/api/v1/voice/live/status',
      timeout: const Duration(seconds: 5),
    );
  }

  @override
  Future<LiveVoiceSessionInfo> createSession(String locale) async {
    final data = await ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/voice/live/session',
      timeout: const Duration(seconds: 10),
      body: {'locale': locale},
    );
    return LiveVoiceSessionInfo.fromJson(data);
  }

  @override
  Future<Map<String, dynamic>> executeTool({
    required String sessionId,
    required String toolName,
    required Map<String, dynamic> arguments,
  }) {
    return ApiService.requestJson(
      method: 'POST',
      endpoint: '/api/v1/voice/live/tool',
      timeout: const Duration(seconds: 10),
      body: {
        'session_id': sessionId,
        'tool_name': toolName,
        'arguments': arguments,
      },
    );
  }

  @override
  Future<void> closeSession(String sessionId) async {
    await ApiService.requestJson(
      method: 'DELETE',
      endpoint: '/api/v1/voice/live/session/${Uri.encodeComponent(sessionId)}',
      timeout: const Duration(seconds: 5),
    );
  }
}

abstract class LiveVoiceTransport {
  Stream<Map<String, dynamic>> get messages;
  Future<void> connect(LiveVoiceSessionInfo session);
  Future<void> sendAudioFrame(Uint8List pcm16kFrame);
  Future<void> sendToolResponse(String callId, String name, Map<String, dynamic> result);
  Future<void> sendInterrupt();
  Future<void> close();
}

class WebSocketLiveVoiceTransport implements LiveVoiceTransport {
  WebSocket? _socket;
  StreamSubscription<dynamic>? _sub;
  final StreamController<Map<String, dynamic>> _controller =
      StreamController<Map<String, dynamic>>.broadcast();

  @override
  Stream<Map<String, dynamic>> get messages => _controller.stream;

  @override
  Future<void> connect(LiveVoiceSessionInfo session) async {
    final baseUri = Uri.parse(session.wsUrl);
    final wsUri = baseUri.replace(
      queryParameters: {'access_token': session.ephemeralToken},
    );
    _socket = await WebSocket.connect(wsUri.toString())
        .timeout(const Duration(seconds: 10));
    _sub = _socket!.listen(
      (raw) {
        try {
          final text = raw is String ? raw : utf8.decode(raw as List<int>);
          final decoded = jsonDecode(text);
          if (decoded is Map<String, dynamic>) {
            _controller.add(decoded);
          }
        } catch (_) {
          // Ignore malformed provider frames without logging payloads.
        }
      },
      onError: (_) {
        if (!_controller.isClosed) {
          _controller.add({'__error__': 'network_error'});
        }
      },
      onDone: () {
        if (!_controller.isClosed) {
          _controller.add({'__done__': true});
        }
      },
    );

    _socket!.add(jsonEncode({
      'setup': {
        'model': session.model,
        'generationConfig': {
          'responseModalities': ['AUDIO'],
        },
      },
    }));
  }

  @override
  Future<void> sendAudioFrame(Uint8List pcm16kFrame) async {
    final socket = _socket;
    if (socket == null || socket.readyState != WebSocket.open) {
      throw StateError('Live voice socket is not connected.');
    }
    socket.add(jsonEncode({
      'realtimeInput': {
        'mediaChunks': [
          {
            'mimeType': 'audio/pcm;rate=$kGeminiLiveInputSampleRateHz',
            'data': base64Encode(pcm16kFrame),
          },
        ],
      },
    }));
  }

  @override
  Future<void> sendToolResponse(
    String callId,
    String name,
    Map<String, dynamic> result,
  ) async {
    final socket = _socket;
    if (socket == null || socket.readyState != WebSocket.open) return;
    socket.add(jsonEncode({
      'toolResponse': {
        'functionResponses': [
          {
            'id': callId,
            'name': name,
            'response': result,
          },
        ],
      },
    }));
  }

  @override
  Future<void> sendInterrupt() async {
    final socket = _socket;
    if (socket == null || socket.readyState != WebSocket.open) return;
    socket.add(jsonEncode({
      'clientContent': {
        'turnComplete': true,
      },
    }));
  }

  @override
  Future<void> close() async {
    await _sub?.cancel();
    _sub = null;
    try {
      await _socket?.close();
    } catch (_) {}
    _socket = null;
  }
}

abstract class LiveAudioPlayer {
  bool get isSupported;
  Future<void> start();
  Future<void> enqueuePcm24k(Uint8List pcmBytes);
  Future<void> clearBuffer();
  Future<void> stop();
}

/// Honest default until a native 24 kHz PCM playback plugin is installed and
/// device-tested on Android/iOS.
class UnavailableLiveAudioPlayer implements LiveAudioPlayer {
  @override
  bool get isSupported => false;

  @override
  Future<void> start() async {}

  @override
  Future<void> enqueuePcm24k(Uint8List pcmBytes) async {}

  @override
  Future<void> clearBuffer() async {}

  @override
  Future<void> stop() async {}
}

/// Contained Gemini Live voice session controller.
/// Falls back to the existing on-device STT/TTS path whenever live audio is
/// disabled, unsupported, unauthorized, or fails.
class GeminiLiveVoiceController extends ChangeNotifier {
  final LiveSessionClient _sessionClient;
  final LiveVoiceTransport _transport;
  final LiveAudioPlayer _audioPlayer;
  final Future<bool> Function() _requestMicrophonePermission;
  final VoidCallback? _onFallbackToStandard;

  LiveVoiceState _state = LiveVoiceState.idle;
  LiveVoiceSessionInfo? _session;
  StreamSubscription<Map<String, dynamic>>? _msgSub;
  String _partialTranscript = '';
  String _lastFinalTranscript = '';
  String? _errorMessage;
  bool _isMuted = false;
  bool _active = false;
  int _framesSent = 0;

  GeminiLiveVoiceController({
    LiveSessionClient? sessionClient,
    LiveVoiceTransport? transport,
    LiveAudioPlayer? audioPlayer,
    Future<bool> Function()? requestMicrophonePermission,
    VoidCallback? onFallbackToStandard,
  })  : _sessionClient = sessionClient ?? ApiLiveSessionClient(),
        _transport = transport ?? WebSocketLiveVoiceTransport(),
        _audioPlayer = audioPlayer ?? UnavailableLiveAudioPlayer(),
        _requestMicrophonePermission =
            requestMicrophonePermission ?? (() async => false),
        _onFallbackToStandard = onFallbackToStandard;

  LiveVoiceState get state => _state;
  String get partialTranscript => _partialTranscript;
  String get lastFinalTranscript => _lastFinalTranscript;
  String? get errorMessage => _errorMessage;
  bool get isMuted => _isMuted;
  bool get isActive => _active;
  int get framesSent => _framesSent;
  String? get activeSessionId => _session?.sessionId;

  Future<bool> startSession({
    required String locale,
    required bool hasAudioDisclosureConsent,
  }) async {
    if (_active || _session != null) {
      await _cleanupSession(notify: false);
    }
    _errorMessage = null;
    _partialTranscript = '';
    _framesSent = 0;

    if (!hasAudioDisclosureConsent) {
      _setState(LiveVoiceState.fallbackToStandard,
          error: 'Audio transmission consent is required for live voice.');
      _onFallbackToStandard?.call();
      return false;
    }

    final normalizedLocale = normalizeGeminiLiveLocale(locale);
    if (normalizedLocale == null) {
      _setState(LiveVoiceState.fallbackToStandard,
          error: 'Unsupported live voice language; using standard voice.');
      _onFallbackToStandard?.call();
      return false;
    }

    if (!_audioPlayer.isSupported) {
      _setState(LiveVoiceState.fallbackToStandard,
          error: 'Streaming PCM playback is unavailable on this build.');
      _onFallbackToStandard?.call();
      return false;
    }

    _setState(LiveVoiceState.checkingAvailability);
    try {
      final status = await _sessionClient.getStatus();
      if (status['available'] != true) {
        _setState(LiveVoiceState.fallbackToStandard,
            error: (status['reason'] ?? 'Live voice unavailable.').toString());
        _onFallbackToStandard?.call();
        return false;
      }
    } catch (_) {
      _setState(LiveVoiceState.fallbackToStandard,
          error: 'Live voice status check failed.');
      _onFallbackToStandard?.call();
      return false;
    }

    _setState(LiveVoiceState.requestingPermission);
    final permitted = await _requestMicrophonePermission();
    if (!permitted) {
      _setState(LiveVoiceState.error,
          error: 'Microphone permission is required for voice.');
      return false;
    }

    _setState(LiveVoiceState.connecting);
    try {
      final session = await _sessionClient.createSession(normalizedLocale);
      _session = session;
      _msgSub = _transport.messages.listen(_handleServerMessage);
      await _audioPlayer.start();
      await _transport.connect(session);
      _active = true;
      _isMuted = false;
      _setState(LiveVoiceState.listening);
      return true;
    } catch (_) {
      await _cleanupSession(notify: false);
      _setState(LiveVoiceState.fallbackToStandard,
          error: 'Live voice connection failed; using standard voice.');
      _onFallbackToStandard?.call();
      return false;
    }
  }

  Future<void> sendAudioFrame(Uint8List pcm16kFrame) async {
    if (!_active || _isMuted) return;
    final session = _session;
    if (session == null) return;
    if (DateTime.now().toUtc().isAfter(session.expiresAt)) {
      await _cleanupSession(notify: false);
      _setState(LiveVoiceState.fallbackToStandard,
          error: 'Live voice session expired.');
      _onFallbackToStandard?.call();
      return;
    }

    validatePcm16kFrame(pcm16kFrame, maxBytes: session.maxFrameBytes);
    await _transport.sendAudioFrame(pcm16kFrame);
    _framesSent++;
  }

  void toggleMute() {
    if (!_active) return;
    _isMuted = !_isMuted;
    _setState(_isMuted ? LiveVoiceState.muted : LiveVoiceState.listening);
  }

  Future<void> interrupt() async {
    if (!_active) return;
    await _audioPlayer.clearBuffer();
    await _transport.sendInterrupt();
    _setState(LiveVoiceState.interrupted);
    _setState(_isMuted ? LiveVoiceState.muted : LiveVoiceState.listening);
  }

  Future<bool> retry({
    required String locale,
    required bool hasAudioDisclosureConsent,
  }) {
    return startSession(
      locale: locale,
      hasAudioDisclosureConsent: hasAudioDisclosureConsent,
    );
  }

  Future<void> cancel() async {
    await _audioPlayer.clearBuffer();
    await _cleanupSession(notify: true);
  }

  Future<void> stop() async {
    await _cleanupSession(notify: true);
  }

  Future<void> _handleServerMessage(Map<String, dynamic> msg) async {
    if (!_active) return;
    if (msg['__error__'] != null) {
      await _cleanupSession(notify: false);
      _setState(LiveVoiceState.fallbackToStandard,
          error: 'Live voice connection lost.');
      _onFallbackToStandard?.call();
      return;
    }
    if (msg['__done__'] == true) {
      await _cleanupSession(notify: true);
      return;
    }

    final toolCall = msg['toolCall'];
    if (toolCall is Map<String, dynamic>) {
      final calls = toolCall['functionCalls'];
      final session = _session;
      if (calls is List && session != null) {
        for (final call in calls) {
          if (call is! Map<String, dynamic>) continue;
          final callId = (call['id'] ?? '').toString();
          final name = (call['name'] ?? '').toString();
          final args = call['args'] is Map<String, dynamic>
              ? call['args'] as Map<String, dynamic>
              : <String, dynamic>{};
          try {
            final reply = await _sessionClient.executeTool(
              sessionId: session.sessionId,
              toolName: name,
              arguments: args,
            );
            await _transport.sendToolResponse(callId, name, reply);
          } catch (_) {
            await _transport.sendToolResponse(callId, name, {
              'tool_name': name,
              'result': {'status': 'unavailable'},
            });
          }
        }
      }
      return;
    }

    final serverContent = msg['serverContent'];
    if (serverContent is Map<String, dynamic>) {
      if (serverContent['interrupted'] == true) {
        await _audioPlayer.clearBuffer();
        _setState(LiveVoiceState.interrupted);
        return;
      }

      final modelTurn = serverContent['modelTurn'];
      if (modelTurn is Map<String, dynamic> && modelTurn['parts'] is List) {
        for (final part in modelTurn['parts'] as List) {
          if (part is! Map<String, dynamic>) continue;
          final text = part['text'];
          if (text is String && text.isNotEmpty) {
            _partialTranscript = '$_partialTranscript$text';
            notifyListeners();
          }
          final inlineData = part['inlineData'];
          if (inlineData is Map<String, dynamic>) {
            final mime = (inlineData['mimeType'] ?? '').toString();
            final data = inlineData['data'];
            if (mime.startsWith('audio/pcm') && data is String && data.isNotEmpty) {
              try {
                final bytes = base64Decode(data);
                if (bytes.isNotEmpty && bytes.length.isEven) {
                  _setState(LiveVoiceState.speaking);
                  await _audioPlayer.enqueuePcm24k(bytes);
                }
              } catch (_) {}
            }
          }
        }
      }

      if (serverContent['turnComplete'] == true) {
        _lastFinalTranscript = _partialTranscript.trim();
        _partialTranscript = '';
        _setState(_isMuted ? LiveVoiceState.muted : LiveVoiceState.listening);
      }
    }
  }

  Future<void> _cleanupSession({required bool notify}) async {
    final sessionId = _session?.sessionId;
    _active = false;
    _session = null;
    _partialTranscript = '';
    await _msgSub?.cancel();
    _msgSub = null;
    await _transport.close();
    await _audioPlayer.stop();
    if (sessionId != null) {
      try {
        await _sessionClient.closeSession(sessionId);
      } catch (_) {}
    }
    if (notify) {
      _setState(LiveVoiceState.idle);
    }
  }

  void _setState(LiveVoiceState next, {String? error}) {
    _state = next;
    _errorMessage = error;
    notifyListeners();
  }

  @override
  void dispose() {
    unawaited(_cleanupSession(notify: false));
    super.dispose();
  }
}
