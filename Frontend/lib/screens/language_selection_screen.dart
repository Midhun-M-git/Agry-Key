import '../services/tts_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geocoding/geocoding.dart';
import '../core/app_state.dart';
import '../core/locale_provider.dart';
import '../l10n/app_localizations.dart';
import '../services/location_service.dart';
import '../i18n/translations.dart';
import 'role_selection_screen.dart';

class LanguageSelectionScreen extends ConsumerStatefulWidget {
  /// Set true only for manual developer/tester inspection of AI machine translations.
  static const bool showUnreviewedLanguages = false;
  const LanguageSelectionScreen({super.key});

  @override
  ConsumerState<LanguageSelectionScreen> createState() =>
      _LanguageSelectionScreenState();
}

class _LanguageSelectionScreenState
    extends ConsumerState<LanguageSelectionScreen> {
  int _guide = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && !ref.read(localeProvider.notifier).hasExplicitSelection) {
        _introduce();
      }
    });
  }

  Future<void> _introduce() async {
    final id = ++_guide;
    for (final entry in const {
      'ml': 'മലയാളത്തിന് രണ്ടാമത്തെ വരിയിൽ തൊടൂ.',
      'en': 'For English, tap the first row.',
      'ta': 'தமிழுக்கு மூன்றாவது வரியைத் தொடுங்கள்.',
    }.entries) {
      if (!mounted ||
          id != _guide ||
          ModalRoute.of(context)?.isCurrent != true ||
          TTSService.isMuted ||
          WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) {
        return;
      }
      await TTSService.speak(entry.value, language: entry.key);
    }
  }

  void _choose(String code) {
    _guide++;
    TTSService.stop();
    ref.read(localeProvider.notifier).setLocale(Locale(code), isExplicit: true);
    TTSService.speak(
        switch (code) {
          'ml' => 'മലയാളം. തുടരാൻ താഴെയുള്ള പച്ച ബട്ടൺ അമർത്തൂ.',
          'ta' => 'தமிழ். தொடர கீழே உள்ள பச்சை பொத்தானை அழுத்துங்கள்.',
          'en' => 'English. Tap the green button below to continue.',
          'hi' => 'हिन्दी। आगे बढ़ने के लिए नीचे हरा बटन दबाएँ।',
          'kn' => 'ಕನ್ನಡ. ಮುಂದುವರಿಯಲು ಕೆಳಗಿನ ಹಸಿರು ಗುಂಡಿಯನ್ನು ಒತ್ತಿ.',
          'te' => 'తెలుగు. కొనసాగడానికి కింద ఉన్న ఆకుపచ్చ బటన్ నొక్కండి.',
          'mr' => 'मराठी. पुढे जाण्यासाठी खालील हिरवे बटण दाबा.',
          'bn' => 'বাংলা। এগিয়ে যেতে নিচের সবুজ বোতামটি চাপুন।',
          'gu' => 'ગુજરાતી. આગળ વધવા માટે નીચેનું લીલું બટન દબાવો.',
          'pa' => 'ਪੰਜਾਬੀ। ਅੱਗੇ ਵਧਣ ਲਈ ਹੇਠਾਂ ਹਰਾ ਬਟਨ ਦਬਾਓ।',
          'or' => 'ଓଡ଼ିଆ। ଆଗକୁ ଯିବା ପାଇଁ ତଳେ ଥିବା ସବୁଜ ବଟନ୍ ଦବାନ୍ତୁ।',
          'ur' => 'اردو۔ آگے بڑھنے کے لیے نیچے سبز بٹن دبائیں۔',
          'as' => 'অসমীয়া। আগবাঢ়িবলৈ তলৰ সেউজীয়া বুটামটো টিপক।',
          _ => supportedLanguages.firstWhere((l) => l.code == code).nativeName,
        },
        language: code);
  }

  bool _detecting = false;

  Future<void> _detectLocationAndPrompt() async {
    _guide++;
    TTSService.stop();
    setState(() => _detecting = true);
    var suggestedLanguage = false;
    try {
      final position = await LocationService.getCurrentLocation();
      if (!mounted || position == null) return;

      ref.read(locationProvider.notifier).update(
            latitude: position.latitude,
            longitude: position.longitude,
          );

      final placemarks = await placemarkFromCoordinates(
        position.latitude,
        position.longitude,
      ).timeout(const Duration(seconds: 3));
      if (!mounted || placemarks.isEmpty) return;
      final place = placemarks.first;
      final detectedState = place.administrativeArea ?? '';
      final detectedDistrict =
          place.subAdministrativeArea ?? place.locality ?? '';
      if (detectedState.isEmpty && detectedDistrict.isEmpty) return;

      final suggested =
          ref.read(localeProvider.notifier).checkLocationLanguageSuggestion(
                regionState: detectedState,
                district: detectedDistrict,
              );

      if (suggested != null &&
          mounted &&
          ModalRoute.of(context)?.isCurrent == true) {
        suggestedLanguage = true;
        _showBilingualLanguageSuggestionDialog();
      }
    } catch (_) {
      // Language selection also works without GPS and network access.
    } finally {
      if (mounted) {
        setState(() => _detecting = false);
        if (!suggestedLanguage && ModalRoute.of(context)?.isCurrent == true) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(
              content: Text(context.l10n.isMalayalam
                  ? 'പട്ടികയിൽ നിന്ന് ഭാഷ തിരഞ്ഞെടുക്കുക.'
                  : 'Choose your preferred language from the list.')));
        }
      }
    }
  }

  void _showBilingualLanguageSuggestionDialog() {
    showDialog(
      context: context,
      barrierDismissible: false,
      builder: (ctx) => AlertDialog(
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        title: const Text(
          "Switch to Malayalam?\nമലയാളത്തിലേക്ക് മാറ്റണോ?",
          style:
              TextStyle(fontSize: 17, fontWeight: FontWeight.bold, height: 1.3),
        ),
        content: const SingleChildScrollView(
          child: Text(
            "Your device location appears to be in Kerala. Would you like to use Agry-Key in Malayalam?\n\nനിങ്ങൾ കേരളത്തിലാണെന്ന് കാണുന്നു. അഗ്രി-കീ മലയാളത്തിൽ ഉപയോഗിക്കാൻ താല്പര്യമുണ്ടോ?",
            style: TextStyle(fontSize: 14, height: 1.4, color: Colors.black87),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () {
              Navigator.pop(ctx);
              ref
                  .read(localeProvider.notifier)
                  .setLocale(const Locale('en'), isExplicit: true);
            },
            child: const Text("Keep English\nഇംഗ്ലീഷിൽ തുടരുക",
                textAlign: TextAlign.center),
          ),
          ElevatedButton(
            onPressed: () {
              Navigator.pop(ctx);
              ref
                  .read(localeProvider.notifier)
                  .setLocale(const Locale('ml'), isExplicit: true);
            },
            style: ElevatedButton.styleFrom(
              backgroundColor: Colors.green.shade700,
              foregroundColor: Colors.white,
            ),
            child: const Text("Switch to Malayalam\nമലയാളം തിരഞ്ഞെടുക്കുക",
                textAlign: TextAlign.center),
          ),
        ],
      ),
    );
  }

  Widget _buildLanguageTile({
    required String code,
    required String title,
    required String nativeSubtitle,
    required bool isSelected,
  }) {
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 12),
      child: ElevatedButton(
        onPressed: () => _choose(code),
        style: ElevatedButton.styleFrom(
          elevation: 0,
          backgroundColor: isSelected ? const Color(0xFFE8F5E9) : Colors.white,
          foregroundColor: isSelected ? Colors.green.shade900 : Colors.black87,
          side: BorderSide(
            color: isSelected ? Colors.green : Colors.grey.shade300,
            width: isSelected ? 2.0 : 1.0,
          ),
          shape:
              RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
          padding: const EdgeInsets.symmetric(vertical: 16, horizontal: 18),
        ),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: const TextStyle(
                        fontSize: 16, fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    nativeSubtitle,
                    style: TextStyle(
                      fontSize: 13,
                      color: isSelected
                          ? Colors.green.shade800
                          : Colors.grey.shade600,
                    ),
                  ),
                ],
              ),
            ),
            const Icon(Icons.volume_up_outlined),
            if (isSelected)
              const Icon(Icons.check_circle, color: Colors.green, size: 22),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final currentLocale = ref.watch(localeProvider);
    final l10n = context.l10n;

    return Scaffold(
      backgroundColor: const Color(0xFFF8FBF5),
      bottomNavigationBar: SafeArea(
          top: false,
          minimum: const EdgeInsets.fromLTRB(20, 8, 20, 16),
          child: Align(
              heightFactor: 1,
              child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 420),
                  child: SizedBox(
                      width: double.infinity,
                      child: ElevatedButton.icon(
                        key: const Key('confirm-language'),
                        onPressed: () {
                          _guide++;
                          TTSService.stop();
                          ref
                              .read(localeProvider.notifier)
                              .setLocale(currentLocale, isExplicit: true);
                          Navigator.push(
                              context,
                              MaterialPageRoute(
                                  builder: (_) => const RoleSelectionScreen()));
                        },
                        icon: const Icon(Icons.check_circle_rounded),
                        label: Text(
                            switch (currentLocale.languageCode) {
                              'en' || 'ml' => l10n.actionConfirm,
                              _ => supportedLanguages
                                      .where((l) =>
                                          l.code == currentLocale.languageCode)
                                      .firstOrNull
                                      ?.nativeName ??
                                  l10n.actionConfirm,
                            },
                            textAlign: TextAlign.center,
                            style: const TextStyle(
                                fontWeight: FontWeight.bold, fontSize: 17)),
                        style: ElevatedButton.styleFrom(
                            minimumSize: const Size(0, 54),
                            backgroundColor: Colors.green.shade700,
                            foregroundColor: Colors.white,
                            shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(14))),
                      ))))),
      body: SafeArea(
        child: LayoutBuilder(
          builder: (context, constraints) {
            return SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 420),
                  child: Column(
                    children: [
                      const SizedBox(height: 20),
                      Container(
                        height: 90,
                        width: 90,
                        decoration: BoxDecoration(
                          color: Colors.green.shade50,
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(color: Colors.green.shade200),
                        ),
                        child: Icon(Icons.eco,
                            size: 50, color: Colors.green.shade800),
                      ),
                      const SizedBox(height: 12),
                      Text(
                        l10n.appTitle,
                        style: TextStyle(
                          fontSize: 28,
                          fontWeight: FontWeight.bold,
                          color: Colors.green.shade900,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        l10n.appSubtitle,
                        textAlign: TextAlign.center,
                        style: TextStyle(
                            fontSize: 13, color: Colors.grey.shade600),
                      ),
                      const SizedBox(height: 30),
                      Text(
                        l10n.langPromptTitle,
                        style: const TextStyle(
                            fontSize: 20, fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 6),
                      if (!ref
                          .read(localeProvider.notifier)
                          .hasExplicitSelection)
                        TextButton.icon(
                          icon: const Icon(Icons.location_on_outlined),
                          label: Text(_detecting
                              ? (l10n.isMalayalam
                                  ? 'പരിശോധിക്കുന്നു…'
                                  : 'Checking…')
                              : (l10n.isMalayalam
                                  ? 'സ്ഥലം ഉപയോഗിച്ച് ഭാഷ നിർദ്ദേശിക്കുക'
                                  : 'Suggest a language using my location')),
                          onPressed:
                              _detecting ? null : _detectLocationAndPrompt,
                        ),
                      const SizedBox(height: 20),
                      ...supportedLanguages
                          .map((language) => _buildLanguageTile(
                                code: language.code,
                                title: language.nativeName,
                                nativeSubtitle:
                                    '${language.englishName} · ${language.speechLocale.replaceAll('_', '-')}',
                                isSelected:
                                    currentLocale.languageCode == language.code,
                              )),
                    ],
                  ),
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}
