import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:record/record.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'api_service.dart';

/// speech_to_text owns the microphone and cannot export its original audio.
/// Release that session first, then ask for a short repeat with permission.
class CloudSpeech {
  static bool _active = false;

  static Uint8List wav(Uint8List pcm) {
    final bytes = ByteData(44 + pcm.length);
    void tag(int offset, String value) {
      bytes.buffer
          .asUint8List()
          .setRange(offset, offset + 4, ascii.encode(value));
    }

    tag(0, 'RIFF');
    bytes.setUint32(4, 36 + pcm.length, Endian.little);
    tag(8, 'WAVE');
    tag(12, 'fmt ');
    bytes.setUint32(16, 16, Endian.little);
    bytes.setUint16(20, 1, Endian.little);
    bytes.setUint16(22, 1, Endian.little);
    bytes.setUint32(24, 16000, Endian.little);
    bytes.setUint32(28, 32000, Endian.little);
    bytes.setUint16(32, 2, Endian.little);
    bytes.setUint16(34, 16, Endian.little);
    tag(36, 'data');
    bytes.setUint32(40, pcm.length, Endian.little);
    bytes.buffer.asUint8List().setRange(44, 44 + pcm.length, pcm);
    return bytes.buffer.asUint8List();
  }

  static Future<String?> retry(BuildContext context, String locale) async {
    if (_active || !context.mounted) return null;
    _active = true;
    final language = locale.split(RegExp('[_-]')).first.toLowerCase();
    final ml = language == 'ml';
    try {
      final status = await ApiService.requestJson(
          method: 'GET',
          endpoint: '/api/v1/voice/status',
          timeout: const Duration(seconds: 4));
      if (status['available'] != true || !context.mounted) return null;
      final prefs = await SharedPreferences.getInstance();
      const consent = 'cloud_speech_permission_v1';
      if (!context.mounted) return null;
      if (prefs.getBool(consent) != true) {
        final ok = await showDialog<bool>(
            context: context,
            builder: (ctx) => AlertDialog(
                  title:
                      Text(ml ? 'ഒന്നു കൂടി പറയാമോ?' : 'Can you say it again?'),
                  content: Text(ml
                      ? 'ഫോണിന് മനസ്സിലാകാത്തപ്പോൾ വീണ്ടും പറയുന്ന ശബ്ദം എഴുത്താക്കാൻ Gemini-ക്ക് അയക്കട്ടെ?'
                      : 'When your phone misses words, may we send a short repeat to Gemini to turn it into text?'),
                  actions: [
                    TextButton(
                        onPressed: () => Navigator.pop(ctx, false),
                        child: Text(ml ? 'വേണ്ട' : 'No')),
                    FilledButton(
                        onPressed: () => Navigator.pop(ctx, true),
                        child: Text(ml ? 'ശരി' : 'Allow')),
                  ],
                ));
        if (ok != true) return null;
        await prefs.setBool(consent, true);
      }
      if (!context.mounted) return null;
      final audio = await showDialog<Uint8List>(
          context: context,
          barrierDismissible: false,
          builder: (_) => _Repeat(ml: ml));
      if (audio == null || audio.isEmpty || !context.mounted) return null;
      final reply = await ApiService.requestJson(
          method: 'POST',
          endpoint: '/api/v1/voice/transcribe',
          timeout: const Duration(seconds: 10),
          body: {
            'language': locale.replaceAll('_', '-'),
            'audioBase64': base64Encode(wav(audio)),
          });
      return reply['transcript']?.toString().trim();
    } catch (_) {
      return null;
    } finally {
      _active = false;
    }
  }
}

class _Repeat extends StatefulWidget {
  final bool ml;
  const _Repeat({required this.ml});
  @override
  State<_Repeat> createState() => _RepeatState();
}

class _RepeatState extends State<_Repeat> with WidgetsBindingObserver {
  final recorder = AudioRecorder();
  final pcm = BytesBuilder();
  StreamSubscription<Uint8List>? subscription;
  Timer? timer;
  bool busy = true;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    start();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (mounted && state == AppLifecycleState.paused) Navigator.pop(context);
  }

  Future<void> start() async {
    try {
      final stream = await recorder.startStream(const RecordConfig(
          encoder: AudioEncoder.pcm16bits, sampleRate: 16000, numChannels: 1));
      if (!mounted) return;
      subscription = stream.listen(pcm.add, onError: (_) {
        if (mounted) Navigator.pop(context);
      });
      setState(() => busy = false);
      timer = Timer(const Duration(seconds: 15), send);
    } catch (_) {
      if (mounted) Navigator.pop(context);
    }
  }

  Future<void> send() async {
    if (busy || !mounted) return;
    setState(() => busy = true);
    timer?.cancel();
    try {
      await recorder.stop();
      if (mounted) Navigator.pop(context, pcm.toBytes());
    } catch (_) {
      if (mounted) Navigator.pop(context);
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    timer?.cancel();
    subscription?.cancel();
    recorder.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(busy
            ? '…'
            : widget.ml
                ? 'ഇപ്പോൾ പറയൂ'
                : 'Please repeat now'),
        content: Text(
            widget.ml ? 'Gemini · 15 സെക്കൻഡ്' : 'Gemini · up to 15 seconds'),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context),
              child: Text(widget.ml ? 'റദ്ദാക്കുക' : 'Cancel')),
          FilledButton(
              onPressed: busy ? null : send,
              child: Text(widget.ml ? 'അയയ്ക്കുക' : 'Send')),
        ],
      );
}
