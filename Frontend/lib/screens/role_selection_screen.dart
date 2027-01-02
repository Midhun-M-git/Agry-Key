import '../services/tts_service.dart';
import 'package:flutter/material.dart';
import '../utils/localization.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';
import 'login_screen.dart';

class RoleSelectionScreen extends ConsumerStatefulWidget {
  const RoleSelectionScreen({super.key});

  @override
  ConsumerState<RoleSelectionScreen> createState() =>
      _RoleSelectionScreenState();
}

class _RoleSelectionScreenState extends ConsumerState<RoleSelectionScreen> {
  String? selectedRole;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && ModalRoute.of(context)?.isCurrent == true) _guideRole();
    });

    if (AppState.selectedRole.isNotEmpty) {
      selectedRole = AppState.selectedRole;
    }
  }

  void _guideRole([String? choice]) {
    final lang = Localizations.localeOf(context).languageCode;
    final message = switch (lang) {
      'ml' => choice == null
          ? 'കർഷകനാണെങ്കിൽ ആദ്യത്തെ കാർഡിൽ തൊടൂ. വാങ്ങാനാണെങ്കിൽ രണ്ടാമത്തേതിൽ തൊടൂ.'
          : '${choice == "FARMER" ? "കർഷകൻ" : "വാങ്ങുന്നയാൾ"}. തുടരാൻ താഴെയുള്ള ബട്ടൺ അമർത്തൂ.',
      'hi' => choice == null
          ? 'खेती करने के लिए पहला कार्ड दबाएँ। खरीदने के लिए दूसरा कार्ड दबाएँ।'
          : 'आगे बढ़ने के लिए नीचे का बटन दबाएँ।',
      'kn' => choice == null
          ? 'ರೈತರಾದರೆ ಮೊದಲ ಕಾರ್ಡ್ ಒತ್ತಿ. ಖರೀದಿಸಲು ಎರಡನೇ ಕಾರ್ಡ್ ಒತ್ತಿ.'
          : 'ಮುಂದುವರಿಯಲು ಕೆಳಗಿನ ಗುಂಡಿಯನ್ನು ಒತ್ತಿ.',
      'te' => choice == null
          ? 'రైతు అయితే మొదటి కార్డు నొక్కండి. కొనడానికి రెండో కార్డు నొక్కండి.'
          : 'కొనసాగడానికి కింది బటన్ నొక్కండి.',
      'ta' => choice == null
          ? 'விவசாயி என்றால் முதல் அட்டையைத் தொடுங்கள். வாங்க இரண்டாவது அட்டையைத் தொடுங்கள்.'
          : 'தொடர கீழே உள்ள பொத்தானை அழுத்துங்கள்.',
      _ => choice == null
          ? 'To farm, tap the first card. To buy, tap the second card.'
          : '${choice == "FARMER" ? "Farmer" : "Buyer"}. Tap the bottom button to continue.',
    };
    TTSService.stop();
    TTSService.speak(message, language: lang);
  }

  void selectRole(String role) {
    setState(() {
      selectedRole = role;
    });
    _guideRole(role);
    ref.read(authProvider.notifier).setRole(role);
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final compact = MediaQuery.sizeOf(context).width < 360 ||
        MediaQuery.textScalerOf(context).scale(16) > 21;
    return Scaffold(
      appBar: AppBar(
        title: const Text("AgriKey"),
        centerTitle: true,
        actions: [
          IconButton(
              onPressed: () => _guideRole(), icon: const Icon(Icons.volume_up))
        ],
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            const SizedBox(height: 20),
            Text(
              L10n.get(
                "Who Are You?",
                "നിങ്ങൾ ആരാണ്?",
                "आप कौन हैं?",
                "நீங்கள் யார்?",
              ),
              style: const TextStyle(
                fontSize: 28,
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 30),
            Card(
              color: selectedRole == "FARMER" ? Colors.green.shade100 : null,
              child: ListTile(
                selected: selectedRole == "FARMER",
                trailing: selectedRole == "FARMER"
                    ? const Icon(Icons.check_circle)
                    : null,
                leading: compact
                    ? null
                    : const Icon(
                        Icons.agriculture,
                        size: 40,
                        color: Colors.green,
                      ),
                title: Text(
                  L10n.get(
                    "Farmer / Producer",
                    "കർഷകൻ / ഉത്പാദകൻ",
                    "किसान / उत्पादक",
                    "விவசாயி / உற்பத்தியாளர்",
                  ),
                ),
                subtitle: Text(
                  L10n.get(
                    "Manage crops, weather, diseases and sell products.",
                    "വിളകൾ, കാലാവസ്ഥ, രോഗങ്ങൾ എന്നിവ നിയന്ത്രിക്കുകയും ഉൽപ്പന്നങ്ങൾ വിൽക്കുകയും ചെയ്യുക.",
                    "फसल, मौसम, रोग प्रबंधन और उत्पाद बिक्री करें।",
                    "பயிர்கள், வானிலை, நோய்கள் மற்றும் விற்பனையை நிர்வகிக்கவும்.",
                  ),
                ),
                onTap: () => selectRole("FARMER"),
              ),
            ),
            const SizedBox(height: 20),
            Card(
              color: selectedRole == "BUYER" ? Colors.blue.shade100 : null,
              child: ListTile(
                selected: selectedRole == "BUYER",
                trailing: selectedRole == "BUYER"
                    ? const Icon(Icons.check_circle)
                    : null,
                leading: compact
                    ? null
                    : const Icon(
                        Icons.shopping_cart,
                        size: 40,
                        color: Colors.blue,
                      ),
                title: Text(
                  L10n.get(
                    "Buyer / Consumer",
                    "വാങ്ങുന്നയാൾ / ഉപഭോക്താവ്",
                    "खरीदार / उपभोक्ता",
                    "வாங்குபவர் / நுகர்வோர்",
                  ),
                ),
                subtitle: Text(
                  L10n.get(
                    "Browse products and buy directly from farmers.",
                    "കർഷകരിൽ നിന്ന് നേരിട്ട് ഉൽപ്പന്നങ്ങൾ വാങ്ങുക.",
                    "किसानों से सीधे उत्पाद खरीदें।",
                    "விவசாயிகளிடமிருந்து நேரடியாக வாங்குங்கள்.",
                  ),
                ),
                onTap: () => selectRole("BUYER"),
              ),
            ),
          ],
        ),
      ),
      bottomNavigationBar: SafeArea(
        minimum: const EdgeInsets.fromLTRB(20, 8, 20, 16),
        child: SizedBox(
          width: double.infinity,
          child: ElevatedButton(
            onPressed: selectedRole == null
                ? null
                : () {
                    ref.read(authProvider.notifier).setRole(selectedRole!);

                    TTSService.stop();
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const PhoneLoginScreen(),
                      ),
                    );
                  },
            child: Text(
              L10n.get(
                "Continue",
                "തുടരുക",
                "जारी रखें",
                "தொடரவும்",
              ),
            ),
          ),
        ),
      ),
    );
  }
}
