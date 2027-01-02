import '../utils/spoken_phone.dart';
import '../utils/indic_digits.dart';
import 'package:flutter/material.dart';
import '../utils/localization.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;
import '../core/locale_provider.dart';
import '../i18n/translations.dart';
import 'otp_screen.dart';
import '../core/app_state.dart';
import '../services/token_service.dart';
import '../services/api_service.dart';
import '../services/tts_service.dart';
import '../services/mic_turn.dart';
import 'market_screen.dart';
import 'easy_farm.dart';

class LoginScreen extends StatelessWidget {
  const LoginScreen({super.key});
  @override
  Widget build(BuildContext context) => EasyFarm(openPhone: () {
        Navigator.push(context,
            MaterialPageRoute(builder: (_) => const PhoneLoginScreen()));
      });
}

class PhoneLoginScreen extends ConsumerStatefulWidget {
  const PhoneLoginScreen({super.key});

  @override
  ConsumerState<PhoneLoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<PhoneLoginScreen> {
  final TextEditingController phoneController = TextEditingController();
  late final stt.SpeechToText _speech;
  bool _isLoading = false;
  bool _isListening = false;

  @override
  void initState() {
    super.initState();
    _speech = stt.SpeechToText();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && ModalRoute.of(context)?.isCurrent == true) _guide();
    });
    // Auto-strip country code prefix if autofilled by Android
    phoneController.addListener(() {
      final text = phoneController.text;
      if (text.startsWith("+91")) {
        phoneController.text = text.substring(3).trim();
        phoneController.selection = TextSelection.fromPosition(
          TextPosition(offset: phoneController.text.length),
        );
      }
    });
  }

  @override
  void dispose() {
    final active = _turn?.active == true;
    _turn?.close();
    if (active) _speech.stop().catchError((Object _) {});
    phoneController.dispose();
    super.dispose();
  }

  int _session = 0;
  MicTurn? _turn;
  void _guide({bool failed = false, bool ready = false}) {
    final code = ref.read(localeProvider).languageCode;
    final message = switch (code) {
      'ml' => failed
          ? 'നമ്പർ കിട്ടിയില്ല. മൈക്ക് അമർത്തി ഓരോ അക്കമായി വീണ്ടും പറയൂ. വില അറിയാൻ താഴെയുള്ള കോമ്പസ് അമർത്താം.'
          : ready
              ? 'നമ്പർ കിട്ടി. കോഡ് ലഭിക്കാൻ അമ്പടയാളം അമർത്തൂ. കോഡ് ആരോടും പറയരുത്.'
              : 'മൈക്ക് അമർത്തി ഫോൺ നമ്പർ ഓരോ അക്കമായി പറയൂ. വില മാത്രം അറിയാൻ താഴെയുള്ള കോമ്പസ് അമർത്തൂ.',
      'ta' => failed
          ? 'எண் கிடைக்கவில்லை. மைக்கை அழுத்தி மீண்டும் சொல்லுங்கள்.'
          : ready
              ? 'குறியீடு பெற அம்பை அழுத்துங்கள். யாரிடமும் குறியீட்டை சொல்லாதீர்கள்.'
              : 'மைக்கை அழுத்தி கைபேசி எண்ணை ஒவ்வொரு இலக்கமாகச் சொல்லுங்கள். விலை அறிய கீழே உள்ள திசைகாட்டியை அழுத்துங்கள்.',
      _ => failed
          ? 'I missed the number. Tap the microphone and say each digit again. For prices, tap the compass below.'
          : ready
              ? 'Number received. Tap the arrow to get a code. Keep your code private.'
              : 'Tap the microphone and say your phone number one digit at a time. For market prices without login, tap the compass below.',
    };
    TTSService.speak(message, language: code);
  }

  Future<void> _listenForPhoneNumber() async {
    if (_isListening) {
      _session++;
      _turn?.close();
      await _speech.cancel();
      if (mounted) setState(() => _isListening = false);
      return;
    }
    try {
      final session = ++_session;
      phoneController.clear();
      setState(() => _isListening = true);
      await TTSService.stop();
      if (!mounted || session != _session) return;
      final available = await _speech.initialize();
      if (!mounted || session != _session) return;
      if (!available) {
        _voiceUnavailable();
        return;
      }
      final langCode = ref.read(localeProvider).languageCode;
      final speechLocale = MicTurn.localeFor(langCode);
      final turn = _turn = MicTurn();
      turn.bind(_speech, (_) {
        if (!mounted || session != _session || !_isListening) return;
        setState(() => _isListening = false);
        if (ModalRoute.of(context)?.isCurrent == true) _guide(failed: true);
      });
      setState(() => _isListening = true);
      await _speech.listen(
        listenOptions: stt.SpeechListenOptions(
            localeId: speechLocale, listenFor: const Duration(seconds: 8)),
        onResult: (result) {
          if (!mounted ||
              session != _session ||
              !turn.active ||
              !result.finalResult ||
              ModalRoute.of(context)?.isCurrent != true) {
            return;
          }
          turn.close();
          _session++;
          setState(() => _isListening = false);
          final digits = spokenMobile(result.recognizedWords);
          phoneController.value = TextEditingValue(text: digits ?? '');
          _guide(failed: digits == null, ready: digits != null);
        },
      );
    } catch (_) {
      _turn?.close();
      if (mounted) _voiceUnavailable();
    }
  }

  void _voiceUnavailable() {
    _session++;
    setState(() => _isListening = false);
    final code = ref.read(localeProvider).languageCode;
    final message = switch (code) {
      'ml' =>
        'മൈക്ക് ലഭ്യമല്ല. വില അറിയാൻ താഴെയുള്ള കോമ്പസ് അമർത്തൂ. സംസാരിക്കാൻ ഫോണിൽ മൈക്ക് അനുവദിക്കണം.',
      'ta' =>
        'மைக் கிடைக்கவில்லை. விலை அறிய கீழே உள்ள திசைகாட்டியை அழுத்துங்கள்.',
      _ =>
        'Microphone unavailable. Tap the compass below for prices. To speak, check microphone access on your phone.',
    };
    TTSService.speak(message, language: code);
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  String? _normalizeInput(String raw) {
    final digits = normalizeIndicDigits(raw).replaceAll(RegExp(r'\D'), '');
    if (digits.length == 10 && RegExp(r'^[6-9]').hasMatch(digits)) {
      return "+91$digits";
    } else if (digits.length == 12 &&
        digits.startsWith('91') &&
        RegExp(r'^[6-9]').hasMatch(digits.substring(2))) {
      return "+$digits";
    } else if (digits.length == 11 &&
        digits.startsWith('0') &&
        RegExp(r'^[6-9]').hasMatch(digits.substring(1))) {
      return "+91${digits.substring(1)}";
    }
    return null;
  }

  Future<void> sendOtp() async {
    _session++;
    TTSService.stop();
    final rawPhone = phoneController.text.trim();
    final normalized = _normalizeInput(rawPhone);

    if (normalized == null) {
      _guide(failed: true);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            L10n.get(
              "Please enter a valid 10-digit mobile number",
              "ദയവായി സാധുവായ 10 അക്ക മൊബൈൽ നമ്പർ നൽകുക",
              "कृपया 10 अंकों का वैध मोबाइल नंबर दर्ज करें",
              "சரியான 10 இலக்க மொபைல் எண்ணை உள்ளிடவும்",
            ),
          ),
          backgroundColor: Colors.red.shade700,
        ),
      );
      return;
    }

    setState(() {
      _isLoading = true;
    });

    try {
      ref.read(authProvider.notifier).setPhoneNumber(normalized);
      await TokenService.saveLanguage(ref.read(languageProvider))
          .timeout(const Duration(seconds: 5));
      await TokenService.saveRole(
        ref.read(authProvider).selectedRole.isNotEmpty
            ? ref.read(authProvider).selectedRole
            : "FARMER",
      ).timeout(const Duration(seconds: 5));
      await TokenService.saveUserDetails(
        phoneNumber: normalized,
      ).timeout(const Duration(seconds: 5));
    } catch (error) {
      debugPrint('[Login] Could not save login state: $error');
      if (mounted) {
        setState(() => _isLoading = false);
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
              content: Text('Could not prepare login. Please try again.')),
        );
      }
      return;
    }

    final result = await ApiService.sendOtp(normalized);

    if (!mounted) return;
    setState(() {
      _isLoading = false;
    });

    if (result["success"] == true) {
      final developmentOtp = result["development_otp"] as String?;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(developmentOtp == null
              ? "OTP sent to your mobile number"
              : "Staging test OTP: $developmentOtp"),
          backgroundColor: Colors.green.shade700,
          duration: const Duration(seconds: 8),
        ),
      );
      Navigator.push(
        context,
        MaterialPageRoute(
          builder: (context) => const OtpScreen(),
        ),
      );
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(result["message"] ?? "Failed to send OTP"),
          backgroundColor: Colors.red.shade700,
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final selectedCode = ref.watch(localeProvider).languageCode;
    final ml = selectedCode == 'ml';
    final compact = MediaQuery.sizeOf(context).width < 360 ||
        MediaQuery.textScalerOf(context).scale(16) > 20;
    final selectedLanguage = supportedLanguages.firstWhere(
      (language) => language.code == selectedCode,
      orElse: () => supportedLanguages.first,
    );

    return Scaffold(
      backgroundColor: const Color(0xFFF8FBF5),
      appBar: AppBar(
        backgroundColor: const Color(0xFF2E7D32),
        foregroundColor: Colors.white,
        titleSpacing: 16,
        title: compact
            ? const Text('AgriKey',
                maxLines: 1, overflow: TextOverflow.ellipsis)
            : Row(
                children: [
                  ClipRRect(
                    borderRadius: BorderRadius.circular(8),
                    child: Container(
                      color: Colors.white,
                      padding: const EdgeInsets.all(2),
                      child: Image.asset('assets/images/logo.png',
                          width: 30, height: 30),
                    ),
                  ),
                  const SizedBox(width: 10),
                  const Text('AGRI KEY',
                      style:
                          TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                ],
              ),
        actions: [
          PopupMenuButton<AppLanguage>(
            tooltip: ml ? 'ഭാഷ തിരഞ്ഞെടുക്കുക' : 'Choose language',
            onSelected: (language) {
              ref
                  .read(localeProvider.notifier)
                  .setLocale(Locale(language.code));
            },
            itemBuilder: (context) => supportedLanguages
                .map((language) => PopupMenuItem<AppLanguage>(
                      value: language,
                      child: Wrap(
                        spacing: 10,
                        children: [
                          SizedBox(
                            child: Text(language.nativeName,
                                style: const TextStyle(
                                    fontWeight: FontWeight.w600)),
                          ),
                          Text(language.englishName,
                              style: const TextStyle(color: Colors.black54)),
                        ],
                      ),
                    ))
                .toList(),
            child: compact
                ? const Padding(
                    padding: EdgeInsets.all(14), child: Icon(Icons.language))
                : Container(
                    height: 48,
                    margin: const EdgeInsets.only(right: 12),
                    padding: const EdgeInsets.symmetric(horizontal: 10),
                    decoration: BoxDecoration(
                      color: Colors.white.withValues(alpha: .14),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Row(
                      children: [
                        const Icon(Icons.language, size: 17),
                        const SizedBox(width: 6),
                        Text(selectedLanguage.nativeName,
                            style: const TextStyle(
                                fontSize: 12, fontWeight: FontWeight.bold)),
                      ],
                    ),
                  ),
          ),
        ],
      ),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 480),
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const SizedBox(height: 12),
                Column(
                  children: [
                    Container(
                      width: 92,
                      height: 92,
                      decoration: const BoxDecoration(
                        color: Color(0xFFE8F5E9),
                        shape: BoxShape.circle,
                      ),
                      padding: const EdgeInsets.all(15),
                      child: Image.asset('assets/images/logo.png',
                          fit: BoxFit.contain),
                    ),
                    const SizedBox(height: 16),
                    Text(
                      L10n.get(
                        'Welcome to AGRI KEY',
                        'AGRI KEY-ലേക്ക് സ്വാഗതം',
                        'AGRI KEY में आपका स्वागत है',
                        'AGRI KEY-க்கு வரவேற்கிறோம்',
                      ),
                      textAlign: TextAlign.center,
                      style: const TextStyle(
                        fontSize: 23,
                        fontWeight: FontWeight.w800,
                        color: Color(0xFF1B5E20),
                      ),
                    ),
                    const SizedBox(height: 5),
                    Text(
                      L10n.get(
                        'Use your mobile number to continue',
                        'തുടരാൻ നിങ്ങളുടെ മൊബൈൽ നമ്പർ നൽകുക',
                        'आगे बढ़ने के लिए मोबाइल नंबर लिखें',
                        'தொடர மொபைல் எண்ணை உள்ளிடவும்',
                      ),
                      textAlign: TextAlign.center,
                      style:
                          TextStyle(color: Colors.grey.shade600, fontSize: 13),
                    ),
                  ],
                ),
                const SizedBox(height: 22),
                Card(
                  elevation: 3,
                  color: Colors.white,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(18),
                    side: const BorderSide(color: Color(0xFFDDF1DF)),
                  ),
                  child: Padding(
                    padding: const EdgeInsets.all(20),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Wrap(
                          alignment: WrapAlignment.spaceBetween,
                          crossAxisAlignment: WrapCrossAlignment.center,
                          children: [
                            Text(
                              L10n.get('Mobile number', 'മൊബൈൽ നമ്പർ',
                                  'मोबाइल नंबर', 'மொபைல் எண்'),
                              style: const TextStyle(
                                  fontSize: 14, fontWeight: FontWeight.w700),
                            ),
                            TextButton.icon(
                              onPressed: _isListening ? null : () => _guide(),
                              icon: const Icon(Icons.volume_up_outlined,
                                  size: 17),
                              label: Text(L10n.get(
                                  'Listen', 'കേൾക്കുക', 'सुनें', 'கேளுங்கள்')),
                            ),
                          ],
                        ),
                        TextField(
                          controller: phoneController,
                          keyboardType: TextInputType.phone,
                          autofillHints: const [
                            AutofillHints.telephoneNumber,
                            AutofillHints.telephoneNumberNational,
                          ],
                          maxLength: 10,
                          decoration: InputDecoration(
                            counterText: '',
                            prefixIcon: const Icon(Icons.phone,
                                color: Color(0xFF2E7D32)),
                            prefixText: '+91  ',
                            prefixStyle: const TextStyle(
                                fontWeight: FontWeight.bold,
                                color: Colors.black87,
                                fontSize: 16),
                            hintText:
                                ml ? '10 അക്ക നമ്പർ' : '10-digit mobile number',
                            filled: true,
                            fillColor: Colors.white,
                            suffixIcon: IconButton(
                              tooltip: _isListening
                                  ? (ml
                                      ? 'ശബ്ദ ഇൻപുട്ട് നിർത്തുക'
                                      : 'Stop voice input')
                                  : (ml
                                      ? 'മൊബൈൽ നമ്പർ പറയുക'
                                      : 'Speak mobile number'),
                              onPressed:
                                  _isLoading ? null : _listenForPhoneNumber,
                              icon: Icon(
                                  _isListening ? Icons.mic : Icons.mic_none,
                                  color: const Color(0xFF2E7D32)),
                            ),
                            border: OutlineInputBorder(
                                borderRadius: BorderRadius.circular(12)),
                            enabledBorder: OutlineInputBorder(
                              borderRadius: BorderRadius.circular(12),
                              borderSide:
                                  BorderSide(color: Colors.grey.shade300),
                            ),
                            focusedBorder: OutlineInputBorder(
                              borderRadius: BorderRadius.circular(12),
                              borderSide: const BorderSide(
                                  color: Color(0xFF2E7D32), width: 1.5),
                            ),
                          ),
                        ),
                        const SizedBox(height: 14),
                        ConstrainedBox(
                          constraints: const BoxConstraints(minHeight: 52),
                          child: ElevatedButton(
                            onPressed:
                                _isLoading || _isListening ? null : sendOtp,
                            style: ElevatedButton.styleFrom(
                              backgroundColor: const Color(0xFF4CAF50),
                              foregroundColor: Colors.white,
                              shape: RoundedRectangleBorder(
                                  borderRadius: BorderRadius.circular(12)),
                              elevation: 2,
                            ),
                            child: _isLoading
                                ? const SizedBox(
                                    height: 22,
                                    width: 22,
                                    child: CircularProgressIndicator(
                                        strokeWidth: 2, color: Colors.white))
                                : Row(
                                    mainAxisAlignment: MainAxisAlignment.center,
                                    children: [
                                      const Icon(Icons.arrow_forward, size: 19),
                                      const SizedBox(width: 8),
                                      Expanded(
                                        child: Text(
                                          L10n.get(
                                            'Continue with mobile number',
                                            'മൊബൈൽ നമ്പർ ഉപയോഗിച്ച് തുടരുക',
                                            'मोबाइल नंबर से आगे बढ़ें',
                                            'மொபைல் எண் மூலம் தொடரவும்',
                                          ),
                                          textAlign: TextAlign.center,
                                          style: const TextStyle(
                                              fontSize: 14,
                                              fontWeight: FontWeight.bold),
                                        ),
                                      ),
                                    ],
                                  ),
                          ),
                        ),
                        const SizedBox(height: 14),
                        Row(
                          children: [
                            const Icon(Icons.verified_user_outlined,
                                color: Color(0xFF2E7D32), size: 17),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                L10n.get(
                                  'We’ll send a verification code by SMS.',
                                  'SMS വഴി സ്ഥിരീകരണ കോഡ് അയയ്ക്കും.',
                                ),
                                style: const TextStyle(
                                    fontSize: 11, color: Colors.black54),
                              ),
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 18),
                const Divider(),
                const SizedBox(height: 12),
                OutlinedButton.icon(
                  onPressed: _isListening
                      ? null
                      : () {
                          _session++;
                          TTSService.stop();
                          Navigator.push(
                            context,
                            MaterialPageRoute(
                                builder: (_) => const MarketScreen()),
                          );
                        },
                  icon: const Icon(Icons.explore_outlined,
                      color: Color(0xFF2E7D32)),
                  label: Text(
                    L10n.get(
                      'Check market prices as a guest',
                      'ലോഗിൻ ചെയ്യാതെ വിപണി വിലകൾ കാണുക',
                      'मंडी भाव देखें (अतिथि मोड)',
                      'சந்தை விலைகளைப் பார்க்கவும்',
                    ),
                    style: const TextStyle(
                        color: Color(0xFF2E7D32), fontWeight: FontWeight.bold),
                  ),
                  style: OutlinedButton.styleFrom(
                    side:
                        const BorderSide(color: Color(0xFF4CAF50), width: 1.4),
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12)),
                    minimumSize: const Size(double.infinity, 50),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
