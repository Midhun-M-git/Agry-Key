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
      case 'Malayalam':
        return 'ml-IN';
      case 'Tamil':
        return 'ta-IN';
      case 'Hindi':
        return 'hi-IN';
      case 'Kannada':
        return 'kn-IN';
      case 'Telugu':
        return 'te-IN';
      case 'Marathi':
        return 'mr-IN';
      case 'Gujarati':
        return 'gu-IN';
      case 'Bengali':
        return 'bn-IN';
      case 'Punjabi':
        return 'pa-IN';
      case 'Odia':
        return 'or-IN';
      default:
        return 'en-IN';
    }
  }

  /// Sets the active TTS language by language code (e.g. 'ml', 'en').
  static Future<void> setLanguage(String languageCode) async {
    await _init();
    try {
      String bcp47;
      switch (languageCode) {
        case 'ml':
          bcp47 = 'ml-IN';
          break;
        case 'ta':
          bcp47 = 'ta-IN';
          break;
        case 'hi':
          bcp47 = 'hi-IN';
          break;
        case 'kn':
          bcp47 = 'kn-IN';
          break;
        case 'te':
          bcp47 = 'te-IN';
          break;
        case 'mr':
          bcp47 = 'mr-IN';
          break;
        case 'gu':
          bcp47 = 'gu-IN';
          break;
        case 'bn':
          bcp47 = 'bn-IN';
          break;
        case 'pa':
          bcp47 = 'pa-IN';
          break;
        case 'or':
          bcp47 = 'or-IN';
          break;
        default:
          bcp47 = 'en-IN';
      }
      _activeLocale = bcp47;
      await _tts.setLanguage(bcp47);
    } catch (_) {}
  }

  /// Speaks the given text in the requested or currently selected regional language.
  /// If muted by the user, this silently returns.
  static Future<void> speak(String text, {String? language}) async {
    if (isMuted || text.isEmpty) return;
    final id = ++_utterance;
    await _init();
    if (id != _utterance || isMuted) return;

    try {
      final locale = language == null && _activeLocale != null
          ? _activeLocale!
          : getLocaleForLanguage(language);
      await _tts.setLanguage(locale);
      if (id == _utterance && !isMuted) await _tts.speak(text);
    } catch (e) {
      debugPrint('[TTSService] Speak error: $e');
      try {
        if (id != _utterance || isMuted) return;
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
        greeting = "ആവാസ് ചാലു ഹൈ. ഞാൻ സഹായത്തിന് തയ്യാറാണ്.";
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
