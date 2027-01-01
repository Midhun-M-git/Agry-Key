import 'package:flutter/foundation.dart';
import 'package:flutter_tts/flutter_tts.dart';
import '../core/app_state.dart';
import '../i18n/translations.dart';

class TTSService {
  static final FlutterTts _tts = FlutterTts();
  static String? _activeLocale;
  static bool _isInitialized = false;
  static int _utterance = 0;
  static bool isMuted = false;
  static final ValueNotifier<bool> muteNotifier = ValueNotifier<bool>(false);
  static final ValueNotifier<String?> unavailableLocale =
      ValueNotifier<String?>(null);

  // A number such as ₹51.05/kg must keep its five paise in speech.
  static String malayalamAmounts(String text) => text.replaceAllMapped(
          RegExp(
              r'₹([0-9]+(?:,[0-9]{2,3})*)(?:\.([0-9]{1,2}))?(?![0-9]|\.[0-9])(?:/(കിലോ|kg))?'),
          (match) {
        final rupees = match[1]!.replaceAll(',', '');
        final paise = int.parse((match[2] ?? '').padRight(2, '0'));
        return [
          if (match[3] != null) 'കിലോയ്ക്ക്',
          '$rupees രൂപ',
          if (paise > 0) '$paise പൈസ'
        ].join(' ');
      });

  static Future<void> _init() async {
    if (_isInitialized) return;
    try {
      await _tts.setSpeechRate(0.48); // Friendly, clear pacing for farmers
      await _tts.setVolume(1.0);
      await _tts.setPitch(1.0);
      await _tts.awaitSpeakCompletion(true);
      _isInitialized = true;
    } catch (e) {
      debugPrint('[TTSService] Init warning: $e');
    }
  }

  /// Resolves the BCP-47 locale code for the current app language.
  static String getLocaleForLanguage(String? language) =>
      speechLocaleFor(language ?? AppState.selectedLanguage)
          .replaceAll('_', '-');

  /// Sets the active TTS language by language code (e.g. 'ml', 'en').
  static Future<void> setLanguage(String languageCode) async {
    await _init();
    try {
      final bcp47 = getLocaleForLanguage(languageCode);
      _activeLocale = bcp47;
      final available = await _tts.isLanguageAvailable(bcp47);
      unavailableLocale.value = available == true ? null : bcp47;
      if (available == true) await _tts.setLanguage(bcp47);
    } catch (_) {}
  }

  /// Speaks the given text in the requested or currently selected regional language.
  /// If muted by the user, this silently returns.
  static Future<void> speak(String text, {String? language}) async {
    if (isMuted || text.isEmpty) return;
    final id = ++_utterance;
    final locale = language == null && _activeLocale != null
        ? _activeLocale!
        : getLocaleForLanguage(language);
    if (locale.toLowerCase().startsWith('ml') && text.contains('₹')) {
      text = malayalamAmounts(text);
    }
    await _init();
    if (id != _utterance || isMuted) return;

    try {
      final available = await _tts.isLanguageAvailable(locale);
      if (available != true) {
        unavailableLocale.value = locale;
        return;
      }
      unavailableLocale.value = null;
      await _tts.setLanguage(locale);
      if (id == _utterance && !isMuted) await _tts.speak(text);
    } catch (e) {
      debugPrint('[TTSService] Speak error: $e');
      try {
        if (id != _utterance || isMuted) return;
        unavailableLocale.value = locale;
        await _tts.setLanguage('en-IN');
        if (id == _utterance && !isMuted) await _tts.speak(text);
      } catch (_) {}
    }
  }

  /// Toggles mute state. When muted, immediately cuts off any ongoing speech.
  /// When unmuted, greets the user politely.
  static void toggleMute() {
    isMuted = !isMuted;
    muteNotifier.value = isMuted;

    if (isMuted) {
      stop();
    } else {
      final lang = AppState.selectedLanguage;
      String greeting = "Voice companion active.";
      if (lang == 'Malayalam') {
        greeting = "ശബ്ദം ഓണാക്കി. ഞാൻ സഹായിക്കാം.";
      } else if (lang == 'Hindi') {
        greeting = "आवाज़ चालू है। मैं मदद के लिए तैयार हूँ।";
      } else if (lang == 'Tamil') {
        greeting = "ஒலி இயக்கப்பட்டது. நான் உங்களுக்கு உதவ தயார்.";
      }
      speak(greeting);
    }
  }

  /// Explicitly set mute status
  static void setMuted(bool val) {
    if (isMuted == val) return;
    isMuted = val;
    muteNotifier.value = val;
    if (val) {
      stop();
    }
  }

  /// Immediately silences ongoing speech.
  static Future<void> stop() async {
    _utterance++;
    try {
      await _tts.stop();
    } catch (_) {}
  }
}
