import 'dart:async';
import '../i18n/translations.dart';
import 'package:flutter/material.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;

/// The plugin is a singleton and initialize only installs callbacks once.
class MicTurn {
  static MicTurn? _active;
  static final level = ValueNotifier<double>(0);
  Timer? _end;
  bool get active => identical(this, _active);

  void bind(stt.SpeechToText speech, void Function(String?) ended) {
    _active?.close();
    _active = this;
    void finish(String? error) {
      if (!active) return;
      close();
      ended(error);
    }

    speech.errorListener = (error) {
      if (!active) return;
      final reason = error.errorMsg;
      // A final transcript can still follow a native silence callback.
      if (reason.contains('no_match') || reason.contains('speech_timeout')) {
        _end ??= Timer(const Duration(milliseconds: 900), () => finish(reason));
      } else {
        finish(reason);
      }
    };
    speech.statusListener = (status) {
      if (!active) return;
      if (status == 'done' || status == 'notListening') {
        // Android can report silence before delivering the final words.
        _end ??= Timer(const Duration(milliseconds: 900), () => finish(null));
      }
    };
  }

  void sound(double db) {
    if (active && db.isFinite) {
      level.value = ((db + 2) / 14).clamp(0.0, 1.0);
    }
  }

  void close() {
    _end?.cancel();
    if (!active) return;
    _active = null;
    level.value = 0;
    final speech = stt.SpeechToText();
    speech.errorListener = null;
    speech.statusListener = null;
  }

  static String localeFor(String preference) {
    final key = preference.trim().toLowerCase().replaceAll('-', '_');
    return supportedLanguages
            .where((l) =>
                l.englishName.toLowerCase() == key ||
                l.code == key ||
                l.speechLocale.toLowerCase() == key)
            .firstOrNull
            ?.speechLocale ??
        'en_IN';
  }

  static stt.SpeechListenOptions options(String locale) =>
      stt.SpeechListenOptions(
          localeId: locale,
          partialResults: true,
          listenMode: stt.ListenMode.dictation,
          pauseFor: const Duration(seconds: 4),
          listenFor: const Duration(seconds: 45));
}

class MicMeter extends StatelessWidget {
  const MicMeter({super.key});
  @override
  Widget build(BuildContext context) => ValueListenableBuilder<double>(
      valueListenable: MicTurn.level,
      builder: (_, level, child) => Row(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                for (final height in [9, 18, 25, 14, 22, 16, 9])
                  AnimatedContainer(
                      duration: const Duration(milliseconds: 85),
                      width: 4,
                      height: 4 + level * height,
                      margin: const EdgeInsets.symmetric(horizontal: 2),
                      decoration: BoxDecoration(
                          color: const Color(0xffe9ae00),
                          borderRadius: BorderRadius.circular(4)))
              ]));
}
