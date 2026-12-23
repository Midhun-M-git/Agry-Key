import 'package:flutter/foundation.dart';
import 'package:flutter_tts/flutter_tts.dart';
import '../core/app_state.dart';

class TTSService {
  static final FlutterTts _tts = FlutterTts();
  static String? _activeLocale;
  static bool _isInitialized = false;
  static int _utterance = 0;
  static bool isMuted = false;
  static final ValueNotifier<bool> muteNotifier = ValueNotifier<bool>(false);
  static final ValueNotifier<String?> unavailableLocale =
      ValueNotifier<String?>(null);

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
  static String getLocaleForLanguage(String? language) {
    final lang = language ?? AppState.selectedLanguage;
    switch (lang) {
      case 'ml':
      case 'ml-IN':
      case 'Malayalam':
        return 'ml-IN';
      case 'ta':
      case 'ta-IN':
      case 'Tamil':
        return 'ta-IN';
      case 'hi':
      case 'hi-IN':
      case 'Hindi':
        return 'hi-IN';
      case 'kn':
      case 'kn-IN':
      case 'Kannada':
        return 'kn-IN';
      case 'te':
      case 'te-IN':
      case 'Telugu':
        return 'te-IN';
      case 'mr':
      case 'mr-IN':
      case 'Marathi':
        return 'mr-IN';
      case 'gu':
      case 'gu-IN':
      case 'Gujarati':
        return 'gu-IN';
      case 'bn':
      case 'bn-IN':
      case 'Bengali':
        return 'bn-IN';
      case 'pa':
      case 'pa-IN':
      case 'Punjabi':
        return 'pa-IN';
      case 'or':
      case 'or-IN':
      case 'Odia':
        return 'or-IN';
      case 'as':
      case 'Assamese':
        return 'as-IN';
      case 'ur':
      case 'Urdu':
        return 'ur-IN';
      case 'ks':
      case 'Kashmiri':
        return 'ks-IN';
      case 'kok':
      case 'Konkani':
        return 'kok-IN';
      case 'doi':
      case 'Dogri':
        return 'doi-IN';
      case 'mni':
      case 'Manipuri':
        return 'mni-IN';
      case 'brx':
      case 'Bodo':
        return 'brx-IN';
      case 'sa':
      case 'Sanskrit':
        return 'sa-IN';
      case 'sat':
      case 'Santali':
        return 'sat-IN';
      case 'mai':
      case 'Maithili':
        return 'mai-IN';
      case 'ne':
      case 'Nepali':
        return 'ne-IN';
      case 'sd':
      case 'Sindhi':
        return 'sd-IN';
      default:
        return 'en-IN';
    }
  }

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
