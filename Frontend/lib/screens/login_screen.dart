import 'package:flutter/material.dart';
import '../utils/localization.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;
import '../core/locale_provider.dart';
import '../i18n/translations.dart';
import 'otp_screen.dart';
import '../core/app_state.dart';
import '../services/token_service.dart';
import '../services/api_service.dart';
import '../services/tts_service.dart';
import 'market_screen.dart';

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  _LoginScreenState createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final TextEditingController phoneController = TextEditingController();
  final TextEditingController passwordController = TextEditingController();
  final TextEditingController fullNameController = TextEditingController();
  late final stt.SpeechToText _speech;
  bool _isLoading = false;
  bool _isListening = false;
  bool _usePasswordAuth = true;
  bool _isCreateAccount = false;
  bool _obscurePassword = true;

  @override
  void initState() {
    super.initState();
    _speech = stt.SpeechToText();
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
    _speech.stop();
    phoneController.dispose();
    passwordController.dispose();
    fullNameController.dispose();
    super.dispose();
  }

  Future<void> _listenForPhoneNumber() async {
    if (_isListening) {
      await _speech.stop();
      if (mounted) setState(() => _isListening = false);
      return;
    }
    final available = await _speech.initialize();
    if (!available) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
              content: Text('Microphone speech input is unavailable.')),
        );
      }
      return;
    }
    final langCode = ref.read(localeProvider).languageCode;
    final speechLocale = supportedLanguages
        .firstWhere((language) => language.code == langCode,
            orElse: () => supportedLanguages.first)
        .speechLocale;
    setState(() => _isListening = true);
    await _speech.listen(
      localeId: speechLocale,
      listenFor: const Duration(seconds: 8),
      onResult: (result) {
        final digits = result.recognizedWords.replaceAll(RegExp(r'\D'), '');
        if (digits.isNotEmpty && digits.length <= 10) {
          phoneController.value = TextEditingValue(
            text: digits,
            selection: TextSelection.collapsed(offset: digits.length),
          );
        }
        if (result.finalResult && mounted) {
          setState(() => _isListening = false);
        }
      },
    );
  }

  String? _normalizeInput(String raw) {
    final digits = raw.replaceAll(RegExp(r'\D'), '');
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

  Future<void> _submitPasswordAuth() async {
    final normalized = _normalizeInput(phoneController.text.trim());
    if (normalized == null) {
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

    final password = passwordController.text.trim();
    if (password.length < 4) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            L10n.get(
              "Enter a password or PIN with at least 4 characters",
              "കുറഞ്ഞത് 4 അക്ഷരങ്ങളുള്ള പാസ്‌വേഡ് അല്ലെങ്കിൽ പിൻ നൽകുക",
              "कम से कम 4 अक्षरों का पासवर्ड या पिन दर्ज करें",
              "குறைந்தது 4 எழுத்துகள் கொண்ட கடவுச்சொல் அல்லது பின்னை உள்ளிடவும்",
            ),
          ),
          backgroundColor: Colors.red.shade700,
        ),
      );
      return;
    }

    setState(() => _isLoading = true);

    final selectedRole = ref.read(authProvider).selectedRole.isNotEmpty
        ? ref.read(authProvider).selectedRole
        : "FARMER";
    final langCode = ref.read(localeProvider).languageCode;

    try {
      ref.read(authProvider.notifier).setPhoneNumber(normalized);
      await TokenService.saveLanguage(ref.read(languageProvider))
          .timeout(const Duration(seconds: 5));
      await TokenService.saveRole(selectedRole)
          .timeout(const Duration(seconds: 5));
    } catch (error) {
      debugPrint('[Login] Could not save login state: $error');
    }

    final result = _isCreateAccount
        ? await ApiService.register(
            phoneNumber: normalized,
            password: password,
            fullName: fullNameController.text.trim().isEmpty
                ? "Farmer"
                : fullNameController.text.trim(),
            role: selectedRole,
            preferredLanguage: langCode,
          )
        : await ApiService.login(
            phoneNumber: normalized,
            password: password,
          );

    if (!mounted) return;
    setState(() => _isLoading = false);

    if (result["success"] == true) {
      final isNewUser = result["is_new_user"] == true || _isCreateAccount;
      final accessToken = result["access_token"] as String? ?? "";
      final refreshToken = result["refresh_token"] as String? ?? "";
      final userData = result["user"] as Map<String, dynamic>? ?? {};

      if (accessToken.isNotEmpty) {
        await TokenService.saveTokens(
          accessToken: accessToken,
          refreshToken: refreshToken,
        );
        ref.read(authProvider.notifier).setTokens(
              accessToken: accessToken,
              refreshToken: refreshToken,
            );
      }

      final userName =
          (userData["full_name"] as String?) ?? fullNameController.text.trim();
      final role = (userData["role"] as String?) ?? selectedRole;
      final rawProfileId = userData["farmer_profile_id"];
      AppState.farmerProfileId =
          rawProfileId != null ? int.tryParse(rawProfileId.toString()) : null;
      if (userName.isNotEmpty) {
        ref.read(userProvider.notifier).update(userName: userName);
      }
      if (role.isNotEmpty) {
        ref.read(authProvider.notifier).setRole(role);
      }
      await TokenService.saveUserDetails(
        userName: userName,
        phoneNumber: normalized,
      );

      if (!mounted) return;
      if (role == "BUYER") {
        context.go('/buyer');
      } else if (isNewUser) {
        context.go('/location-setup');
      } else {
        context.go('/dashboard');
      }
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(result["message"] ?? "Authentication failed"),
          backgroundColor: Colors.red.shade700,
        ),
      );
    }
  }

  Future<void> sendOtp() async {
    final rawPhone = phoneController.text.trim();
    final normalized = _normalizeInput(rawPhone);

    if (normalized == null) {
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
        title: Row(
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
                style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
          ],
        ),
        actions: [
          PopupMenuButton<AppLanguage>(
            tooltip: 'Choose language',
            onSelected: (language) {
              ref
                  .read(localeProvider.notifier)
                  .setLocale(Locale(language.code));
            },
            itemBuilder: (context) => supportedLanguages
                .map((language) => PopupMenuItem<AppLanguage>(
                      value: language,
                      child: Row(
                        children: [
                          SizedBox(
                            width: 92,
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
            child: Container(
              height: 38,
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
                        Row(
                          children: [
                            Expanded(
                              child: ChoiceChip(
                                key: const Key('login_mode_password'),
                                label: Center(
                                  child: Text(
                                    L10n.get(
                                      'Password / PIN',
                                      'പാസ്‌വേഡ് / പിൻ',
                                      'पासवर्ड / पिन',
                                      'கடவுச்சொல் / பின்',
                                    ),
                                    style: const TextStyle(
                                      fontSize: 12,
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                ),
                                selected: _usePasswordAuth,
                                selectedColor: const Color(0xFFE8F5E9),
                                onSelected: (_) =>
                                    setState(() => _usePasswordAuth = true),
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: ChoiceChip(
                                key: const Key('login_mode_otp'),
                                label: Center(
                                  child: Text(
                                    L10n.get(
                                      'Mobile OTP',
                                      'മൊബൈൽ OTP',
                                      'मोबाइल OTP',
                                      'மொபைல் OTP',
                                    ),
                                    style: const TextStyle(
                                      fontSize: 12,
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                ),
                                selected: !_usePasswordAuth,
                                selectedColor: const Color(0xFFE8F5E9),
                                onSelected: (_) =>
                                    setState(() => _usePasswordAuth = false),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 12),
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                L10n.get('Mobile number', 'മൊബൈൽ നമ്പർ',
                                    'मोबाइल नंबर', 'மொபைல் எண்'),
                                style: const TextStyle(
                                    fontSize: 14, fontWeight: FontWeight.w700),
                              ),
                            ),
                            TextButton.icon(
                              onPressed: () => TTSService.speak(
                                  'Enter your mobile number to continue.'),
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
                            hintText: '10-digit mobile number',
                            filled: true,
                            fillColor: Colors.white,
                            suffixIcon: IconButton(
                              tooltip: _isListening
                                  ? 'Stop voice input'
                                  : 'Speak mobile number',
                              onPressed: _listenForPhoneNumber,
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
                        if (_usePasswordAuth) ...[
                          if (_isCreateAccount) ...[
                            const SizedBox(height: 12),
                            TextField(
                              controller: fullNameController,
                              textCapitalization: TextCapitalization.words,
                              decoration: InputDecoration(
                                prefixIcon: const Icon(Icons.person_outline,
                                    color: Color(0xFF2E7D32)),
                                hintText: L10n.get(
                                  'Your name (optional)',
                                  'നിങ്ങളുടെ പേര്',
                                  'आपका नाम',
                                  'உங்கள் பெயர்',
                                ),
                                filled: true,
                                fillColor: Colors.white,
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
                          ],
                          const SizedBox(height: 12),
                          TextField(
                            key: const Key('login_password_field'),
                            controller: passwordController,
                            obscureText: _obscurePassword,
                            decoration: InputDecoration(
                              prefixIcon: const Icon(Icons.lock_outline,
                                  color: Color(0xFF2E7D32)),
                              hintText: L10n.get(
                                'Password or 4-digit PIN',
                                'പാസ്‌വേഡ് അല്ലെങ്കിൽ 4 അക്ക പിൻ',
                                'पासवर्ड या 4 अंकों का पिन',
                                'கடவுச்சொல் அல்லது 4 இலக்க பின்',
                              ),
                              filled: true,
                              fillColor: Colors.white,
                              suffixIcon: IconButton(
                                icon: Icon(
                                  _obscurePassword
                                      ? Icons.visibility_outlined
                                      : Icons.visibility_off_outlined,
                                  color: Colors.grey.shade600,
                                ),
                                onPressed: () => setState(
                                    () => _obscurePassword = !_obscurePassword),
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
                        ],
                        const SizedBox(height: 14),
                        SizedBox(
                          height: 52,
                          child: ElevatedButton(
                            key: const Key('login_submit_button'),
                            onPressed: _isLoading
                                ? null
                                : (_usePasswordAuth
                                    ? _submitPasswordAuth
                                    : sendOtp),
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
                                          _usePasswordAuth
                                              ? (_isCreateAccount
                                                  ? L10n.get(
                                                      'Create free account',
                                                      'സൗജന്യ അക്കൗണ്ട് തുടങ്ങുക',
                                                      'मुफ्त खाता बनाएं',
                                                      'இலவச கணக்கை உருவாக்கவும்',
                                                    )
                                                  : L10n.get(
                                                      'Sign in',
                                                      'ലോഗിൻ ചെയ്യുക',
                                                      'लॉग इन करें',
                                                      'உள்நுழையவும்',
                                                    ))
                                              : L10n.get(
                                                  'Send OTP to mobile',
                                                  'മൊബൈലിലേക്ക് OTP അയയ്ക്കുക',
                                                  'मोबाइल पर OTP भेजें',
                                                  'மொபைலுக்கு OTP அனுப்பவும்',
                                                ),
                                          textAlign: TextAlign.center,
                                          maxLines: 2,
                                          overflow: TextOverflow.ellipsis,
                                          style: const TextStyle(
                                              fontSize: 14,
                                              fontWeight: FontWeight.bold),
                                        ),
                                      ),
                                    ],
                                  ),
                          ),
                        ),
                        if (_usePasswordAuth) ...[
                          const SizedBox(height: 8),
                          TextButton(
                            key: const Key('toggle_create_account_button'),
                            onPressed: () => setState(
                                () => _isCreateAccount = !_isCreateAccount),
                            child: Text(
                              _isCreateAccount
                                  ? L10n.get(
                                      'Already registered? Sign in',
                                      'നേരത്തെ അക്കൗണ്ട് ഉണ്ടോ? ലോഗിൻ ചെയ്യുക',
                                      'पहले से खाता है? लॉग इन करें',
                                      'ஏற்கனவே கணக்கு உள்ளதா? உள்நுழையவும்',
                                    )
                                  : L10n.get(
                                      'New farmer? Create free account',
                                      'പുതിയ കർഷകനാണോ? സൗജന്യ അക്കൗണ്ട് തുടങ്ങുക',
                                      'नए किसान हैं? मुफ्त खाता बनाएं',
                                      'புதிய விவசாயியா? இலவச கணக்கை உருவாக்கவும்',
                                    ),
                              style: const TextStyle(
                                color: Color(0xFF1B5E20),
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                        ],
                        const SizedBox(height: 10),
                        Row(
                          children: [
                            const Icon(Icons.verified_user_outlined,
                                color: Color(0xFF2E7D32), size: 17),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                _usePasswordAuth
                                    ? L10n.get(
                                        'Free instant login — no SMS needed.',
                                        'സൗജന്യ ലോഗിൻ — SMS ആവശ്യമില്ല.',
                                        'मुफ्त तुरंत लॉगिन — SMS की आवश्यकता नहीं।',
                                        'இலவச உடனடி உள்நுழைவு — SMS தேவையில்லை.',
                                      )
                                    : L10n.get(
                                        'OTP verification requires active SMS gateway or staging test number.',
                                        'OTP ലോഗിന് SMS സേവനം അല്ലെങ്കിൽ ടെസ്റ്റ് നമ്പർ ആവശ്യമാണ്.',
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
                  onPressed: () {
                    Navigator.push(
                      context,
                      MaterialPageRoute(builder: (_) => const MarketScreen()),
                    );
                  },
                  icon: const Icon(Icons.explore_outlined,
                      color: Color(0xFF2E7D32)),
                  label: Text(
                    L10n.get(
                      'Explore Live Market Prices (Guest Mode)',
                      'തത്സമയ മാർക്കറ്റ് വിലകൾ കാണുക (അതിഥി മോഡ്)',
                      'लाइव मंडी भाव देखें (अतिथि मोड)',
                      'நேரலை சந்தை விலைகளைப் பார்க்கவும்',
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
