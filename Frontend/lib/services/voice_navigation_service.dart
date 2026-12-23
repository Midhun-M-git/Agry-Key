import 'mic_turn.dart';
import '../utils/crop_guide.dart';
import '../utils/soil_voice.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;
import '../core/app_state.dart';
import '../core/locale_provider.dart';
import '../screens/alerts_screen.dart';
import '../screens/ai_assistant_screen.dart';
import '../screens/community_screen.dart';
import '../screens/crop_advisory_screen.dart';
import '../screens/farm_map_measurement_screen.dart';
import '../screens/farmer_orders_screen.dart';
import '../screens/farmer_products_screen.dart';
import '../screens/market_screen.dart';
import '../screens/profile_screen.dart';
import '../screens/profit_intelligence_screen.dart';
import '../screens/schemes_screen.dart';
import '../screens/weather_screen.dart';
import 'planting_cycle.dart';
import 'tts_service.dart';
import 'cloud_speech.dart';
import 'ai_service.dart';
import '../i18n/translations.dart';

/// Interaction states for voice navigation
enum VoiceInteractionState {
  idle,
  listening,
  processing,
  speaking,
  awaitingClarification,
  failed,
}

/// Allowlisted voice navigation commands
enum VoiceCommand {
  openMarket,
  openSchemes,
  openCommunity,
  openWeather,
  openAlerts,
  openCropPlanner,
  openFarmMap,
  openProfitPlanner,
  openProducts,
  openOrders,
  openProfile,
  openAssistant,
  goBack,
  readScreen,
  repeat,
  stopSpeaking,
  changeLanguage,
  askAdvisor,
}

class VoiceNavigationService {
  static final stt.SpeechToText _speech = stt.SpeechToText();
  static MicTurn? _turn;
  static bool _isSpeaking = false;

  static final ValueNotifier<VoiceInteractionState> stateNotifier =
      ValueNotifier<VoiceInteractionState>(VoiceInteractionState.idle);
  static final ValueNotifier<String> lastTranscriptNotifier =
      ValueNotifier<String>("");
  static final ValueNotifier<String> lastResponseNotifier =
      ValueNotifier<String>("");
  static final plantingRequest = ValueNotifier<String?>(null);
  static final ValueNotifier<String?> errorNotifier =
      ValueNotifier<String?>(null);

  static VoiceInteractionState get currentState => stateNotifier.value;
  static bool get isListening =>
      stateNotifier.value == VoiceInteractionState.listening;

  static bool get _isMalayalam => AppState.selectedLanguage == 'Malayalam';
  static bool get _isTamil => AppState.selectedLanguage == 'Tamil';
  static bool get _isHindi => AppState.selectedLanguage == 'Hindi';

  /// Picks en/ml/ta spoken string based on the selected app language.
  static String _tr(String en,
      [String ml = '', String ta = '', String hi = '']) {
    if (_isMalayalam) return ml.isNotEmpty ? ml : en;
    if (_isTamil) return ta.isNotEmpty ? ta : en;
    if (_isHindi) return hi.isNotEmpty ? hi : en;
    return en;
  }

  /// BCP-47-ish STT locale for the selected app language.
  static String get _sttLocaleId {
    final selected = AppState.selectedLanguage;
    return supportedLanguages
            .where((language) =>
                language.code == selected || language.englishName == selected)
            .map((language) => language.speechLocale)
            .firstOrNull ??
        'en_IN';
  }

  /// Allowlisted command parser for English and Malayalam spoken transcripts.
  static VoiceCommand? parseCommand(String transcript) {
    final t = transcript.toLowerCase().trim();
    if (t.isEmpty) return null;

    // Keep farming questions such as "how do I stop pests?" intact.
    final command = t
        .replaceAll(RegExp(r'[.!?,]'), '')
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
    if (RegExp(r'^(?:please )?(?:stop(?: speaking| talking| reading)?|quiet|mute|be quiet|silence)(?: quiet| please)?$')
            .hasMatch(command) ||
        const {
          'നിർത്തുക',
          'നിർത്തൂ',
          'മിണ്ടരുത്',
          'മതി',
          'പോതും',
          'நிறுத்து',
          'அமைதியாக இரு',
          'रुको'
        }.contains(command)) {
      return VoiceCommand.stopSpeaking;
    }
    if (const {
      'repeat',
      'please repeat',
      'repeat please',
      'repeat that',
      'say again',
      'say that again',
      'say again repeat',
      'once more',
      'വീണ്ടും പറയുക',
      'വീണ്ടും പറയൂ',
      'ഒന്നുകൂടി പറയുക',
      'ഒന്നുകൂടി പറയൂ',
      'വീണ്ടും',
      'மீண்டும்',
      'फिर से'
    }.contains(command)) {
      return VoiceCommand.repeat;
    }
    if (RegExp(r'\b(stop|repeat|seed rate|application rate|interest rate|growth rate|how much fertilizer|should i sell|wait to sell)\b')
            .hasMatch(t) ||
        t.contains('വീണ്ടും') ||
        t.contains('വിൽക്കണോ') ||
        t.contains('നിർത്തണോ')) {
      return VoiceCommand.askAdvisor;
    }

    if (RegExp(r'^(what|when|where|which|how|why|should|will|can i|is it|do i)\b')
            .hasMatch(command) &&
        RegExp(r'\b(price|prices|market|sell|plant|crop|weather|rain|spray|water|scheme|subsidy|profit|harvest|irrigate)\b')
            .hasMatch(command)) {
      return VoiceCommand.askAdvisor;
    }
    if (const [
      'വില എത്ര',
      'വിലയെത്ര',
      'എത്ര വില',
      'മഴ പെയ്യുമോ',
      'നനയ്ക്കണോ',
      'നടാമോ',
      'എന്ത് കൃഷി',
      'ലാഭമുണ്ടോ',
      'കിട്ടുമോ'
    ].any(command.contains)) {
      return VoiceCommand.askAdvisor;
    }

    // 3. Read this screen
    if (t.contains("read this screen") ||
        t.contains("read screen") ||
        t.contains("read page") ||
        t.contains("read out") ||
        t.contains("വായിക്കുക") ||
        t.contains("ഈ പേജ് വായിക്കുക") ||
        t.contains("വിവരിക്കുക") ||
        t.contains("வாசி") ||
        t.contains("விவரி") ||
        t.contains("पढ़ो")) {
      return VoiceCommand.readScreen;
    }

    // 4. Change Language
    if (t.contains("change language") ||
        t.contains("switch language") ||
        t.contains("ഭാഷ മാറ്റുക") ||
        t.contains("ഭാഷ മാറുക") ||
        t.contains("malayalam") ||
        t.contains("മലയാളം") ||
        t.contains("english") ||
        t.contains("ഇംഗ്ലീഷ്") ||
        t.contains("language") ||
        t.contains("மொழி") ||
        t.contains("தமிழ்") ||
        t.contains("ஆங்கிலம்") ||
        t.contains("भाषा")) {
      return VoiceCommand.changeLanguage;
    }

    // 5. Open Market
    if (t.contains("open market") ||
        t.contains("market prices") ||
        t.contains("mandi rates") ||
        t.contains("market") ||
        t.contains("mandi") ||
        t.contains("prices") ||
        RegExp(r'\brates?\b').hasMatch(t) ||
        t.contains("മാർക്കറ്റ്") ||
        t.contains("വിപണി") ||
        t.contains("ചന്ത") ||
        t.contains("വില") ||
        t.contains("വിപണി നിരക്കുകൾ") ||
        t.contains("சந்தை") ||
        t.contains("விலை") ||
        t.contains("மண்டி") ||
        t.contains("बाज़ार") ||
        t.contains("भाव")) {
      return VoiceCommand.openMarket;
    }

    // 6. Open Schemes
    if (t.contains("open schemes") ||
        t.contains("government schemes") ||
        t.contains("schemes") ||
        t.contains("subsidies") ||
        t.contains("subsidy") ||
        t.contains("പദ്ധതികൾ") ||
        t.contains("സർക്കാർ പദ്ധതികൾ") ||
        t.contains("സബ്സിഡി") ||
        t.contains("പദ്ധതി") ||
        t.contains("திட்டம்") ||
        t.contains("அரசுத் திட்டம்") ||
        t.contains("மானியம்") ||
        t.contains("योजना") ||
        t.contains("सब्सिडी")) {
      return VoiceCommand.openSchemes;
    }

    // 7. Open Community
    if (t.contains("open community") ||
        t.contains("community") ||
        t.contains("farmer community") ||
        t.contains("discussions") ||
        t.contains("forum") ||
        t.contains("കൂട്ടായ്മ") ||
        t.contains("കർഷക കൂട്ടായ്മ") ||
        t.contains("കമ്മ്യൂണിറ്റി") ||
        t.contains("சமூகம்") ||
        t.contains("மன்றம்") ||
        t.contains("सामुदायिक")) {
      return VoiceCommand.openCommunity;
    }

    // 8. Open Alerts (checked before generic weather to handle "weather alerts")
    if (t.contains("open alerts") ||
        t.contains("weather alerts") ||
        t.contains("alerts") ||
        t.contains("warnings") ||
        t.contains("കാലാവസ്ഥാ മുന്നറിയിപ്പുകൾ") ||
        t.contains("മുന്നറിയിപ്പുകൾ") ||
        t.contains("അറിയിപ്പുകൾ") ||
        t.contains("അറിയിപ്പ്") ||
        t.contains("எச்சரிக்கை") ||
        t.contains("அறிவிப்பு") ||
        t.contains("चेतावनी")) {
      return VoiceCommand.openAlerts;
    }

    // 9. Open Weather
    if (t.contains("open weather") ||
        t.contains("weather forecast") ||
        t.contains("weather") ||
        t.contains("forecast") ||
        t.contains("rain") ||
        t.contains("കാലാവസ്ഥ") ||
        t.contains("മഴ") ||
        t.contains("പ്രവചനം") ||
        t.contains("வானிலை") ||
        t.contains("மழை") ||
        t.contains("मौसम")) {
      return VoiceCommand.openWeather;
    }

    // 10. Open Crop Income Planner
    if (t.contains("open crop planner") ||
        t.contains("crop income planner") ||
        t.contains("income planner") ||
        t.contains("crop planner") ||
        t.contains("വിള വരുമാന പ്ലാനർ") ||
        t.contains("വരുമാന പ്ലാനർ") ||
        t.contains("വിള പ്ലാനർ") ||
        t.contains("பிளானர்") ||
        t.contains("வருமானம்") ||
        t.contains("प्लानर")) {
      return VoiceCommand.openCropPlanner;
    }

    // 10a. Additional app screens (Farm Map, Profit, Products, Orders, Profile, Chat)
    if (t.contains("farm map") ||
        t.contains("open map") ||
        t.contains("measure farm") ||
        t.contains("measure land") ||
        t.contains("plot map") ||
        t.contains("മാപ്പ്") ||
        t.contains("ഭൂമി അളക്കുക") ||
        t.contains("കൃഷിയിടത്തിന്റെ മാപ്പ്")) {
      return VoiceCommand.openFarmMap;
    }
    if (t.contains("profit planner") ||
        t.contains("profit intelligence") ||
        t.contains("open profit") ||
        t.contains("ലാഭം കണക്കാക്കുക") ||
        t.contains("ലാഭ പ്ലാനർ")) {
      return VoiceCommand.openProfitPlanner;
    }
    if (t.contains("open products") ||
        t.contains("my products") ||
        t.contains("farm products") ||
        t.contains("ഉൽപ്പന്നങ്ങൾ")) {
      return VoiceCommand.openProducts;
    }
    if (t.contains("open orders") ||
        t.contains("my orders") ||
        t.contains("ഓർഡറുകൾ")) {
      return VoiceCommand.openOrders;
    }
    if (t.contains("open profile") ||
        t.contains("my profile") ||
        t.contains("പ്രൊഫൈൽ")) {
      return VoiceCommand.openProfile;
    }
    if (t.contains("open chat") ||
        t.contains("open assistant") ||
        t.contains("ai assistant") ||
        t.contains("ai chat") ||
        t.contains("ചാറ്റ് തുറക്കുക")) {
      return VoiceCommand.openAssistant;
    }

    // 10b. Ask the AI advisor — questions and advisory requests in any supported language.
    if (t.contains("what should") ||
        t.contains("which crop") ||
        t.contains("recommend") ||
        t.contains("suggest") ||
        t.contains("advice") ||
        t.contains("advisor") ||
        t.contains("profit") ||
        t.contains("earn") ||
        t.contains("tell me") ||
        t.contains("should i") ||
        t.contains("how much") ||
        t.contains("என்ன") ||
        t.contains("எது") ||
        t.contains("எப்படி") ||
        t.contains("பரிந்துரை") ||
        t.contains("உதவி") ||
        t.contains("லாபம்") ||
        t.contains("ஆலோசனை") ||
        t.contains("क्या") ||
        t.contains("कौन") ||
        t.contains("सुझाव") ||
        t.contains("मुनाफ़ा") ||
        t.contains("सलाह") ||
        t.contains("बताओ")) {
      return VoiceCommand.askAdvisor;
    }

    // 11. Go Back / Home
    if (t.contains("go back") ||
        t.contains("back") ||
        t.contains("home") ||
        t.contains("dashboard") ||
        t.contains("പിന്നോട്ട്") ||
        t.contains("പിന്നോട്ട് പോവുക") ||
        t.contains("ഹോം") ||
        t.contains("മടങ്ങുക") ||
        t.contains("பின் செல்") ||
        t.contains("பின் போ") ||
        t.contains("वापस जाओ")) {
      return VoiceCommand.goBack;
    }

    return null;
  }

  /// Begins listening for an allowlisted voice command or friendly AI talk.
  static Future<void> startListening({
    Future<String?> Function()? checkSoil,
    Widget? Function(String)? guide,
    required BuildContext context,
    WidgetRef? ref,
    String? currentScreenName,
    bool stayInOverlay = false,
  }) async {
    // If speaking, stop speaking first
    if (_isSpeaking) {
      await stopSpeaking();
    }

    _turn?.close();
    final turn = _turn = MicTurn();
    lastTranscriptNotifier.value = '';
    errorNotifier.value = null;
    stateNotifier.value = VoiceInteractionState.listening;
    bool completed = false;
    Future<void> finish(String words, {bool noisy = false}) async {
      if (completed || !context.mounted || !isListening) return;
      completed = true;
      turn.close();
      var transcript = words;
      if (noisy || words.isEmpty) {
        await _speech.cancel();
        if (!context.mounted) return;
        stateNotifier.value = VoiceInteractionState.processing;
        final heard = await CloudSpeech.retry(context, _sttLocaleId);
        if (heard != null && heard.isNotEmpty) transcript = heard;
      }
      if (!context.mounted) return;
      if (transcript.isEmpty) {
        stateNotifier.value = VoiceInteractionState.failed;
        errorNotifier.value = 'Please try again';
        return;
      }
      lastTranscriptNotifier.value = transcript;
      if (currentScreenName == 'dashboard' &&
          checkSoil != null &&
          SoilVoice.requested(transcript)) {
        await stopListening();
        if (!context.mounted) return;
        stateNotifier.value = VoiceInteractionState.processing;
        final reply = await checkSoil();
        if (reply != null &&
            context.mounted &&
            stateNotifier.value == VoiceInteractionState.processing) {
          await _speakResponse(reply);
        }
        if (stateNotifier.value == VoiceInteractionState.processing ||
            stateNotifier.value == VoiceInteractionState.speaking) {
          stateNotifier.value = VoiceInteractionState.idle;
        }
        return;
      }
      await _handleCompletedTranscript(
          guide: guide,
          context: context,
          transcript: transcript,
          ref: ref,
          currentScreenName: currentScreenName,
          stayInOverlay: stayInOverlay);
    }

    try {
      await TTSService.stop();
      final available = await _speech.initialize();
      if (_turn != turn || !context.mounted || !isListening) return;
      if (!available) {
        errorNotifier.value = "Microphone permission denied or unavailable.";
        stateNotifier.value = VoiceInteractionState.failed;
        return;
      }

      turn.bind(_speech, (error) {
        if (_turn != turn || !isListening) return;
        if (error?.contains('permission') == true) {
          errorNotifier.value = 'Allow microphone access in Settings.';
          stateNotifier.value = VoiceInteractionState.failed;
          return;
        }
        finish('');
      });
      await _speech.listen(
        listenOptions: MicTurn.options(_sttLocaleId),
        onSoundLevelChange: turn.sound,
        onResult: (result) {
          if (!turn.active || completed || !context.mounted) return;
          final words = result.recognizedWords.trim();
          lastTranscriptNotifier.value = words;

          if (result.finalResult) {
            final alternatives = result.alternates
                .where((a) => a.recognizedWords.trim().isNotEmpty)
                .toList();
            final match = alternatives
                .where((a) =>
                    parseCommand(a.recognizedWords) != null ||
                    (currentScreenName == 'dashboard' &&
                        checkSoil != null &&
                        SoilVoice.requested(a.recognizedWords)))
                .firstOrNull;
            final best = match ?? alternatives.firstOrNull;
            final score = best?.confidence ?? -1;
            final phrase = best?.recognizedWords.trim() ?? words;
            finish(phrase, noisy: score > 0 && score < 0.55);
          }
        },
      );
    } catch (e) {
      if (_turn != turn) return;
      turn.close();
      debugPrint('[VoiceNav] Exception during startListening: $e');
      errorNotifier.value = e.toString();
      stateNotifier.value = VoiceInteractionState.failed;
    }
  }

  /// Stops STT listening immediately.
  static Future<void> stopListening() async {
    _turn?.close();
    _turn = null;
    try {
      await _speech.stop();
    } catch (_) {}
    if (stateNotifier.value == VoiceInteractionState.listening) {
      stateNotifier.value = VoiceInteractionState.idle;
    }
  }

  /// Stops TTS speech immediately.
  static Future<void> stopSpeaking() async {
    _isSpeaking = false;
    await TTSService.stop();
    if (stateNotifier.value == VoiceInteractionState.speaking) {
      stateNotifier.value = VoiceInteractionState.idle;
    }
  }

  /// Processes completed voice input through the allowlisted command router.
  static Future<void> _handleCompletedTranscript({
    Widget? Function(String)? guide,
    required BuildContext context,
    required String transcript,
    WidgetRef? ref,
    String? currentScreenName,
    bool stayInOverlay = false,
  }) async {
    await stopListening();
    if (!context.mounted) return;
    stateNotifier.value = VoiceInteractionState.processing;

    final planting = declaredPlanting(transcript);
    if (currentScreenName == 'dashboard' && planting != null) {
      stateNotifier.value = VoiceInteractionState.idle;
      plantingRequest.value = planting;
      plantingRequest.value = null;
      if (stayInOverlay && context.mounted && Navigator.canPop(context)) {
        Navigator.pop(context);
      }
      return;
    }
    final command = parseCommand(transcript) ?? VoiceCommand.askAdvisor;

    if (currentScreenName == 'dashboard' &&
        (command == VoiceCommand.readScreen || CropGuide.opens(transcript))) {
      final screen =
          guide?.call(command == VoiceCommand.readScreen ? '' : transcript);
      if (screen != null) {
        final nav = Navigator.of(context);
        stateNotifier.value = VoiceInteractionState.idle;
        if (stayInOverlay && nav.canPop()) nav.pop();
        nav.push(MaterialPageRoute(builder: (_) => screen));
        return;
      }
    }
    await executeCommand(
      context: context,
      command: command,
      transcript: transcript,
      ref: ref,
      currentScreenName: currentScreenName,
      stayInOverlay: stayInOverlay,
    );
  }

  /// Allowlisted command execution router.
  static Future<void> executeCommand({
    required BuildContext context,
    required VoiceCommand command,
    String? transcript,
    WidgetRef? ref,
    String? currentScreenName,
    bool stayInOverlay = false,
  }) async {
    Future<void> openScreen(String ack, Widget screen) async {
      await _speakResponse(ack);
      if (context.mounted) {
        if (stayInOverlay && Navigator.canPop(context)) {
          Navigator.pop(context);
        }
        Navigator.push(context, MaterialPageRoute(builder: (_) => screen));
      }
      stateNotifier.value = VoiceInteractionState.idle;
    }

    switch (command) {
      case VoiceCommand.stopSpeaking:
        await stopSpeaking();
        stateNotifier.value = VoiceInteractionState.idle;
        return;

      case VoiceCommand.repeat:
        if (lastResponseNotifier.value.isNotEmpty) {
          await _speakResponse(lastResponseNotifier.value);
        } else {
          final noRepeatMsg = _tr(
              "No previous answer to repeat yet.",
              "മുൻപ് പറഞ്ഞ മറുപടികളൊന്നുമില്ല.",
              "முந்தைய பதில் எதுவும் இல்லை.");
          await _speakResponse(noRepeatMsg);
        }
        stateNotifier.value = VoiceInteractionState.idle;
        return;

      case VoiceCommand.readScreen:
        final narration = _getScreenNarration(currentScreenName ?? 'Home');
        await _speakResponse(narration);
        stateNotifier.value = VoiceInteractionState.idle;
        return;

      case VoiceCommand.changeLanguage:
        const order = ['en', 'ml', 'ta'];
        final current = ref?.read(localeProvider).languageCode ??
            (AppState.selectedLanguage == 'Malayalam'
                ? 'ml'
                : AppState.selectedLanguage == 'Tamil'
                    ? 'ta'
                    : 'en');
        final next = order[(order.indexOf(current) + 1) % order.length];
        if (ref != null) {
          await ref
              .read(localeProvider.notifier)
              .setLocale(Locale(next), isExplicit: true);
        }
        const names = {'en': 'English', 'ml': 'Malayalam', 'ta': 'Tamil'};
        final ack = _tr(
          'Switched language to ${names[next]}.',
          'ഭാഷ ${names[next]}-ലേക്ക് മാറ്റി.',
          'மொழி ${names[next]}-ஆக மாற்றப்பட்டது.',
        );
        await _speakResponse(ack);
        stateNotifier.value = VoiceInteractionState.idle;
        return;

      case VoiceCommand.openMarket:
        await openScreen(
          _tr("Opening market prices.", "വിപണി നിരക്കുകൾ തുറക്കുന്നു.",
              "சந்தை விலைகளைத் திறக்கிறேன்."),
          const MarketScreen(),
        );
        return;

      case VoiceCommand.openSchemes:
        await openScreen(
          _tr("Opening government schemes.", "സർക്കാർ പദ്ധതികൾ തുറക്കുന്നു.",
              "அரசுத் திட்டங்களைத் திறக்கிறேன்."),
          const SchemesScreen(),
        );
        return;

      case VoiceCommand.openCommunity:
        await openScreen(
          _tr("Opening farmer community.", "കർഷക കൂട്ടായ്മ തുറക്കുന്നു.",
              "விவசாயிகள் சமூகத்தைத் திறக்கிறேன்."),
          const CommunityScreen(),
        );
        return;

      case VoiceCommand.openWeather:
        await openScreen(
          _tr("Opening weather forecast.", "കാലാവസ്ഥ വിവരങ്ങൾ തുറക്കുന്നു.",
              "வானிலை தகவல்களைத் திறக்கிறேன்."),
          const WeatherScreen(),
        );
        return;

      case VoiceCommand.openAlerts:
        await openScreen(
          _tr(
              "Opening weather alerts.",
              "കാലാവസ്ഥാ മുന്നറിയിപ്പുകൾ തുറക്കുന്നു.",
              "எச்சரிக்கைகளைத் திறக்கிறேன்."),
          const AlertsScreen(),
        );
        return;

      case VoiceCommand.openCropPlanner:
        await openScreen(
          _tr(
              "Opening crop advisory and planner.",
              "വിള നിർദേശവും പ്ലാനറും തുറക്കുന്നു.",
              "வருமான திட்டமிடலைத் திறக்கிறேன்."),
          const CropAdvisoryScreen(),
        );
        return;

      case VoiceCommand.openFarmMap:
        await openScreen(
          _tr("Opening farm map.", "കൃഷിയിടത്തിന്റെ മാപ്പ് തുറക്കുന്നു.",
              "பண்ணை வரைபடத்தைத் திறக்கிறேன்."),
          const FarmMapMeasurementScreen(saveDirectlyToBackend: true),
        );
        return;

      case VoiceCommand.openProfitPlanner:
        await openScreen(
          _tr("Opening profit planner.", "ലാഭ പ്ലാനർ തുറക്കുന്നു.",
              "லாப திட்டமிடலைத் திறக்கிறேன்."),
          const ProfitIntelligenceScreen(),
        );
        return;

      case VoiceCommand.openProducts:
        await openScreen(
          _tr("Opening your products.", "നിങ്ങളുടെ ഉൽപ്പന്നങ്ങൾ തുറക്കുന്നു.",
              "உங்கள் பொருட்களைத் திறக்கிறேன்."),
          const FarmerProductsScreen(),
        );
        return;

      case VoiceCommand.openOrders:
        await openScreen(
          _tr("Opening your orders.", "നിങ്ങളുടെ ഓർഡറുകൾ തുറക്കുന്നു.",
              "உங்கள் ஆர்டர்களைத் திறக்கிறேன்."),
          const FarmerOrdersScreen(),
        );
        return;

      case VoiceCommand.openProfile:
        await openScreen(
          _tr("Opening your profile.", "നിങ്ങളുടെ പ്രൊഫൈൽ തുറക്കുന്നു.",
              "உங்கள் சுயவிவரத்தைத் திறக்கிறேன்."),
          const ProfileScreen(),
        );
        return;

      case VoiceCommand.openAssistant:
        await openScreen(
          _tr("Opening chat.", "ചാറ്റ് തുറക്കുന്നു.",
              "உரையாடலைத் திறக்கிறேன்."),
          const AIAssistantScreen(),
        );
        return;

      case VoiceCommand.goBack:
        final ack = _tr("Going back.", "പിന്നോട്ട് പോകുന്നു.",
            "முந்தைய திரைக்குச் செல்கிறேன்.");
        await _speakResponse(ack);
        if (context.mounted && Navigator.canPop(context)) {
          Navigator.pop(context);
        }
        stateNotifier.value = VoiceInteractionState.idle;
        return;

      case VoiceCommand.askAdvisor:
        final question = (transcript ?? '').trim();
        if (question.isEmpty) {
          await _speakResponse(_tr(
            'I did not catch that. Please try saying it again.',
            'അത് വ്യക്തമായില്ല. ഒരിക്കൽ കൂടി പറയൂ.',
            'அது புரியவில்லை. மீண்டும் சொல்லுங்கள்.',
          ));
          stateNotifier.value = VoiceInteractionState.idle;
          return;
        }
        stateNotifier.value = VoiceInteractionState.processing;
        try {
          final langCode = _isMalayalam
              ? 'ml'
              : _isTamil
                  ? 'ta'
                  : _isHindi
                      ? 'hi'
                      : 'en';
          final answer = await AIService.askFarmVoiceQuery(
            question: question,
            language: langCode,
          );
          if (!stayInOverlay &&
              context.mounted &&
              currentScreenName == 'dashboard' &&
              ModalRoute.of(context)?.isCurrent == true) {
            Navigator.push(
                context,
                MaterialPageRoute(
                    builder: (_) => AIAssistantScreen(
                        initialQuestion: question, initialAnswer: answer)));
          }
          await _speakResponse(answer);
        } catch (e) {
          debugPrint('[VoiceNav] Advisor error: $e');
          await _speakResponse(_tr(
            'Sorry, I could not get an answer right now. Please try again.',
            'ക്ഷമിക്കണം, ഇപ്പോൾ ഉത്തരം ലഭ്യമല്ല. വീണ്ടും ശ്രമിക്കുക.',
            'மன்னிக்கவும், இப்போது பதில் பெற முடியவில்லை. மீண்டும் முயற்சிக்கவும்.',
          ));
        }
        stateNotifier.value = VoiceInteractionState.idle;
        return;
    }
  }

  /// Speaks a narration or response with honest limitations, setting state to speaking.
  static Future<void> _speakResponse(String text) async {
    lastResponseNotifier.value = text;
    stateNotifier.value = VoiceInteractionState.speaking;
    _isSpeaking = true;
    await TTSService.speak(text);
    _isSpeaking = false;
  }

  /// Generates truthful, traceable spoken narration explaining data limitations.
  static String _getScreenNarration(String screenName) {
    switch (screenName.toLowerCase()) {
      case 'market':
        return _tr(
            "Check the date on Agmarknet prices. Confirm the price with your buyer before selling.",
            "ഇവ അഗ്മാർക്ക്നെറ്റിലെ ചന്തവിലകളാണ്. തീയതി നോക്കൂ. വിൽക്കുന്നതിന് മുമ്പ് വാങ്ങുന്നയാളുമായി വില ഉറപ്പാക്കൂ.",
            "Agry-Key AI: சந்தை விலைகள். தகவல் மூலம் Agmarknet. இல்லாத விலைகள் கிடைக்கவில்லை என்று குறிக்கப்பட்டுள்ளது, கற்பனை செய்யப்படவில்லை.");

      case 'weather':
        return _tr(
            "Open-Meteo forecasts can differ from the rain in your field. Check local warnings before starting work.",
            "ഇത് ഓപ്പൺ മെറ്റിയോയുടെ കാലാവസ്ഥാ പ്രവചനമാണ്. ഓരോ സ്ഥലത്തും മഴ മാറാം. പണി തുടങ്ങും മുമ്പ് നാട്ടിലെ മുന്നറിയിപ്പുകൾ ശ്രദ്ധിക്കൂ.",
            "Agry-Key AI: Open-Meteo மாதிரி முன்னறிவிப்பு. இது கணினி மாதிரி கணிப்பு, நேரடி நில அளவீடு அல்ல.");

      case 'schemes':
        return _tr(
            "Ask the agriculture office to confirm which schemes you qualify for.",
            "സർക്കാർ സഹായങ്ങൾ ഇവിടെ നോക്കാം. നിങ്ങൾക്ക് കിട്ടുമോ എന്ന് കൃഷിഭവനിൽ ചോദിച്ച് ഉറപ്പാക്കൂ.",
            "Agry-Key AI: அரசின் நலத்திட்டங்கள். சரிபார்க்கப்பட்ட திட்டங்களுக்கு அதிகாரப்பூர்வ இணைப்புகள் உள்ளன.");

      case 'crop_planner':
        return _tr(
            "Compare what you might earn after costs. Yields and prices can change. Profit is uncertain.",
            "ചെലവ് കഴിച്ച് എത്ര കിട്ടിയേക്കാമെന്ന് നോക്കാം. വിളവും വിലയും മാറാം. ലാഭം ഉറപ്പില്ല.",
            "Agry-Key AI: வருமான திட்டமிடல்: விவசாயி உள்ளிட்ட நில அளவும் அதிகாரப்பூர்வ சந்தை விலையும் பயன்படுத்தி நிகர வருமானத்தைக் கணக்கிடும்.");

      case 'alerts':
        return _tr(
            "Check the place and time on each warning. Follow the latest local advice.",
            "മുന്നറിയിപ്പ് ഏത് സ്ഥലത്തേക്കാണെന്നും എപ്പോൾ വരെയാണെന്നും നോക്കൂ. നാട്ടിലെ ഉദ്യോഗസ്ഥരുടെ പുതിയ നിർദേശം പാലിക്കൂ.",
            "Agry-Key AI: உங்கள் மாவட்டத்திற்கான செயலில் உள்ள வானிலை மற்றும் பயிர் ஆலோசனைகள்.");

      default:
        return _tr(
            "Tap the microphone. Ask about your crop, the weather or selling prices. Say repeat to hear it again.",
            "മൈക്ക് അമർത്തൂ. വിളയെക്കുറിച്ചോ മഴയെക്കുറിച്ചോ വിലയെക്കുറിച്ചോ ചോദിക്കൂ. വീണ്ടും കേൾക്കാൻ ഒന്നുകൂടി പറയൂ എന്ന് പറയാം.",
            "Agry-Key AI: முகப்பு. சந்தை, திட்டங்கள், சமூகம், வானிலை, வருமான திட்டமிடல் ஆகிய சேவைகள் உள்ளன.");
    }
  }
}
