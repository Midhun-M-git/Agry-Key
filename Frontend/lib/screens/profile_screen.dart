import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../core/app_state.dart';
import '../core/locale_provider.dart';
import '../models/farm.dart';
import '../services/decision_service.dart';
import '../services/token_service.dart';
import '../utils/localization.dart';
import '../widgets/agricultural_profile_background.dart';
import '../widgets/profile_section_widgets.dart';
import 'ai_assistant_screen.dart';
import 'alerts_screen.dart';
import 'edit_profile_screen.dart';
import 'experts_screen.dart';
import 'farmer_onboarding_screen.dart';
import 'login_screen.dart';
import 'my_orders_screen.dart';
import 'settings_screen.dart';

class ProfileScreen extends ConsumerStatefulWidget {
  const ProfileScreen({super.key});

  @override
  ConsumerState<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends ConsumerState<ProfileScreen> {
  bool _isLoggingOut = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _maybeRefreshSavedFarm();
    });
  }

  Future<void> _maybeRefreshSavedFarm() async {
    if (!mounted) return;
    final current = ref.read(savedFarmProfileProvider).valueOrNull;
    if (current != null) return;
    final token = await TokenService.getAccessToken();
    if (!mounted || token == null || !TokenService.isTokenValid(token)) {
      return;
    }
    try {
      await ref.read(savedFarmProfileProvider.notifier).refresh();
    } catch (_) {
      // Keep UI responsive with cached/local AppState if network is unavailable.
    }
  }

  String _firstNonEmpty(Iterable<String?> candidates) {
    for (final item in candidates) {
      final trimmed = item?.trim() ?? '';
      if (trimmed.isNotEmpty) return trimmed;
    }
    return '';
  }

  String _resolveRoleDisplay(String rawRole, String occupation) {
    final normalized = rawRole.trim().toUpperCase();
    switch (normalized) {
      case 'FARMER':
        return L10n.get('Farmer', 'കർഷകൻ', 'किसान', 'விவசாயி');
      case 'BUYER':
        return L10n.get('Buyer', 'വാങ്ങുന്നയാൾ', 'खरीदार', 'வாங்குபவர்');
      case 'ADMIN':
        return L10n.get('Admin', 'അഡ്മിൻ', 'एडमिन', 'நிர்வாகி');
      default:
        if (rawRole.trim().isNotEmpty) return rawRole.trim();
        if (occupation.trim().isNotEmpty) return occupation.trim();
        return L10n.get('Farmer', 'കർഷകൻ', 'किसान', 'விவசாயி');
    }
  }

  String _resolveLocationDisplay(
    SavedFarmProfile? savedFarm,
    LocationState locState,
  ) {
    final farmJoin = <String>[];
    for (final raw in [savedFarm?.village, savedFarm?.district, savedFarm?.state]) {
      final part = raw?.trim() ?? '';
      if (part.isNotEmpty &&
          !farmJoin.any((existing) => existing.toLowerCase() == part.toLowerCase())) {
        farmJoin.add(part);
      }
    }
    if (farmJoin.isNotEmpty) {
      return farmJoin.join(', ');
    }

    final activeJoin = [
      AppState.activeFarm.district.trim(),
      AppState.activeFarm.state.trim(),
    ].where((v) => v.isNotEmpty).toList();
    if (activeJoin.isNotEmpty) {
      return activeJoin.join(', ');
    }

    final stateJoin = [
      locState.district.trim(),
      locState.state.trim(),
    ].where((v) => v.isNotEmpty).toList();
    if (stateJoin.isNotEmpty) {
      return stateJoin.join(', ');
    }

    final fallback = _firstNonEmpty([
      locState.userLocation,
      AppState.userLocation,
      [
        AppState.district,
        AppState.state,
      ].where((v) => v.trim().isNotEmpty).join(', '),
    ]);
    return fallback;
  }

  String? _resolveLandAreaLabel(SavedFarmProfile? savedFarm) {
    if (savedFarm == null) return null;
    double? totalAcres = savedFarm.totalAcreage;
    if (totalAcres == null || totalAcres <= 0) {
      double sum = 0;
      bool found = false;
      for (final plot in savedFarm.plots) {
        if (plot.acreage != null && plot.acreage! > 0) {
          sum += plot.acreage!;
          found = true;
        }
      }
      if (found) totalAcres = sum;
    }
    if (totalAcres == null || totalAcres <= 0) return null;

    final formatted =
        totalAcres.toStringAsFixed(2).replaceFirst(RegExp(r'\.?0+$'), '');
    final unit = L10n.get('Acres', 'ഏക്കർ', 'एकड़', 'ஏக்கர்');
    return '$formatted $unit';
  }

  String? _resolveCropCountLabel(SavedFarmProfile? savedFarm, String mainCrop) {
    final distinct = <String>{};
    if (savedFarm != null) {
      for (final plot in savedFarm.plots) {
        for (final crop in plot.cropsCurrentlyGrown) {
          final cleaned = crop.trim();
          if (cleaned.isNotEmpty) {
            distinct.add(cleaned.toLowerCase());
          }
        }
      }
    }
    if (distinct.isNotEmpty) {
      return '${distinct.length}';
    }
    if (mainCrop.trim().isNotEmpty) {
      final parts = mainCrop
          .split(',')
          .map((e) => e.trim().toLowerCase())
          .where((e) => e.isNotEmpty)
          .toSet();
      if (parts.isNotEmpty) {
        return '${parts.length}';
      }
    }
    return null;
  }

  String _activeLanguageDisplay(String code, String stateLanguage) {
    switch (code.toLowerCase()) {
      case 'ml':
        return 'മലയാളം';
      case 'hi':
        return 'हिन्दी';
      case 'ta':
        return 'தமிழ்';
      case 'en':
        return 'English';
      default:
        return stateLanguage.isNotEmpty ? stateLanguage : 'English';
    }
  }

  void _openEditProfile() {
    Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const EditProfileScreen()),
    );
  }

  void _openFarmDetailsOptions(bool hasSavedFarm) {
    if (!hasSavedFarm) {
      _openEditProfile();
      return;
    }
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (sheetCtx) {
        return SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 14, 20, 20),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Center(
                  child: Container(
                    width: 40,
                    height: 4,
                    decoration: BoxDecoration(
                      color: Colors.grey.shade300,
                      borderRadius: BorderRadius.circular(4),
                    ),
                  ),
                ),
                const SizedBox(height: 16),
                Text(
                  L10n.get(
                    'Update Farm Details',
                    'കൃഷിയിട വിവരങ്ങൾ പുതുക്കുക',
                    'खेत का विवरण अपडेट करें',
                    'பண்ணை விவரங்களைப் புதுப்பிக்கவும்',
                  ),
                  style: const TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.w800,
                    color: ProfilePalette.inkPrimary,
                  ),
                ),
                const SizedBox(height: 14),
                ProfileMenuTile(
                  icon: Icons.edit_note_rounded,
                  title: L10n.get(
                    'Edit Name & Crop Info',
                    'പേരും വിള വിവരങ്ങളും തിരുത്തുക',
                    'नाम और फसल विवरण संपादित करें',
                    'பெயர் மற்றும் பயிர் விவரங்களைத் திருத்தவும்',
                  ),
                  subtitle: L10n.get(
                    'Update farm name, main crop and location',
                    'ഫാം പേര്, പ്രധാന വിള, സ്ഥലം എന്നിവ മാറ്റുക',
                    'फार्म का नाम, मुख्य फसल और स्थान बदलें',
                    'பண்ணை பெயர், முக்கிய பயிர், இடத்தை மாற்றவும்',
                  ),
                  onTap: () {
                    Navigator.pop(sheetCtx);
                    _openEditProfile();
                  },
                ),
                const SizedBox(height: 10),
                ProfileMenuTile(
                  icon: Icons.map_outlined,
                  title: L10n.get(
                    'Manage Plots & Land Area',
                    'പ്ലോട്ടുകളും വിസ്തൃതിയും നിയന്ത്രിക്കുക',
                    'प्लॉट और भूमि क्षेत्र प्रबंधित करें',
                    'நில அளவு மற்றும் பண்ணை விவரங்கள்',
                  ),
                  subtitle: L10n.get(
                    'Review mapped plots, soil and water sources',
                    'പ്ലോട്ടുകൾ, മണ്ണ്, ജലസ്രോതസ്സുകൾ എന്നിവ കാണുക',
                    'प्लॉट, मिट्टी और पानी के स्रोत देखें',
                    'நிலப் பகுதி, மண் மற்றும் நீர் விவரங்கள்',
                  ),
                  onTap: () {
                    Navigator.pop(sheetCtx);
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const FarmerOnboardingScreen(
                          returnToPrevious: true,
                        ),
                      ),
                    );
                  },
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  void _openHelpSupportSheet() {
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (sheetCtx) {
        return SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 14, 20, 20),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Center(
                  child: Container(
                    width: 40,
                    height: 4,
                    decoration: BoxDecoration(
                      color: Colors.grey.shade300,
                      borderRadius: BorderRadius.circular(4),
                    ),
                  ),
                ),
                const SizedBox(height: 16),
                Text(
                  L10n.get(
                    'Help & Support',
                    'സഹായവും പിന്തുണയും',
                    'सहायता और समर्थन',
                    'உதவி & ஆதரவு',
                  ),
                  style: const TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.w800,
                    color: ProfilePalette.inkPrimary,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  L10n.get(
                    'Connect with agricultural officers or ask the AI assistant.',
                    'കൃഷി ഓഫീസർമാരുമായി ബന്ധപ്പെടുക അല്ലെങ്കിൽ AI സഹായിയോട് ചോദിക്കുക.',
                    'कृषि अधिकारियों से जुड़ें या AI सहायक से पूछें।',
                    'வேளாண்மை அதிகாரிகளைத் தொடர்பு கொள்ளவும் அல்லது AI உதவியாளரிடம் கேட்கவும்.',
                  ),
                  style: const TextStyle(
                    fontSize: 13,
                    color: ProfilePalette.inkSecondary,
                  ),
                ),
                const SizedBox(height: 14),
                ProfileMenuTile(
                  icon: Icons.support_agent_rounded,
                  title: L10n.get(
                    'Agricultural Officers & Helplines',
                    'കൃഷി ഓഫീസർമാരും ഹെൽപ്പ് ലൈനുകളും',
                    'कृषि अधिकारी और हेल्पलाइन',
                    'வேளாண்மை அதிகாரிகள் & உதவி எண்கள்',
                  ),
                  subtitle: L10n.get(
                    'View district Krishi Bhavan and helpline contacts',
                    'ജില്ലാ കൃഷി ഭവൻ, ഹെൽപ്പ് ലൈൻ നമ്പറുകൾ കാണുക',
                    'जिला कृषि भवन और हेल्पलाइन नंबर देखें',
                    'மாவட்ட வேளாண் அலுவலக தொடர்பு எண்கள்',
                  ),
                  onTap: () {
                    Navigator.pop(sheetCtx);
                    Navigator.push(
                      context,
                      MaterialPageRoute(builder: (_) => const ExpertsScreen()),
                    );
                  },
                ),
                const SizedBox(height: 10),
                ProfileMenuTile(
                  icon: Icons.smart_toy_outlined,
                  title: L10n.get(
                    'Ask Agry-Key AI Assistant',
                    'അഗ്രി-കീ AI സഹായിയോട് ചോദിക്കൂ',
                    'एग्री-की AI सहायक से पूछें',
                    'அக்ரி-கீ AI உதவியாளரிடம் கேளுங்கள்',
                  ),
                  subtitle: L10n.get(
                    'Get instant help in your preferred language',
                    'നിങ്ങളുടെ ഭാഷയിൽ ഉടൻ മറുപടി നേടൂ',
                    'अपनी भाषा में तुरंत सहायता पाएं',
                    'உங்கள் மொழியில் உடனடி உதவி பெறுங்கள்',
                  ),
                  onTap: () {
                    Navigator.pop(sheetCtx);
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const AIAssistantScreen(),
                      ),
                    );
                  },
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  void _openLanguagePicker(String activeCode) {
    const languageOptions = [
      (code: 'en', name: 'English', native: 'English', subtitle: 'English'),
      (code: 'ml', name: 'Malayalam', native: 'മലയാളം', subtitle: 'Malayalam'),
      (code: 'hi', name: 'Hindi', native: 'हिन्दी', subtitle: 'Hindi'),
      (code: 'ta', name: 'Tamil', native: 'தமிழ்', subtitle: 'Tamil'),
    ];

    showModalBottomSheet<void>(
      context: context,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (sheetCtx) {
        return SafeArea(
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(20, 14, 20, 20),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Center(
                  child: Container(
                    width: 40,
                    height: 4,
                    decoration: BoxDecoration(
                      color: Colors.grey.shade300,
                      borderRadius: BorderRadius.circular(4),
                    ),
                  ),
                ),
                const SizedBox(height: 16),
                Text(
                  L10n.get(
                    'Choose Language',
                    'ഭാഷ തിരഞ്ഞെടുക്കുക',
                    'भाषा चुनें',
                    'மொழியைத் தேர்ந்தெடுக்கவும்',
                  ),
                  style: const TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.w800,
                    color: ProfilePalette.inkPrimary,
                  ),
                ),
                const SizedBox(height: 12),
                for (final option in languageOptions) ...[
                  Material(
                    color: activeCode == option.code
                        ? ProfilePalette.mintAccent
                        : ProfilePalette.pageSurface,
                    borderRadius: BorderRadius.circular(14),
                    child: InkWell(
                      borderRadius: BorderRadius.circular(14),
                      onTap: () async {
                        ref
                            .read(languageProvider.notifier)
                            .setLanguage(option.name);
                        await ref
                            .read(localeProvider.notifier)
                            .setLocale(Locale(option.code), isExplicit: true);
                        await TokenService.saveLanguage(option.name);
                        if (sheetCtx.mounted) {
                          Navigator.pop(sheetCtx);
                        }
                      },
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 12,
                        ),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(14),
                          border: Border.all(
                            color: activeCode == option.code
                                ? ProfilePalette.leafGreen
                                : ProfilePalette.mintBorder,
                            width: activeCode == option.code ? 1.8 : 1.0,
                          ),
                        ),
                        child: Row(
                          children: [
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    option.native,
                                    style: const TextStyle(
                                      fontSize: 16,
                                      fontWeight: FontWeight.w700,
                                      color: ProfilePalette.inkPrimary,
                                    ),
                                  ),
                                  Text(
                                    option.subtitle,
                                    style: const TextStyle(
                                      fontSize: 12.5,
                                      color: ProfilePalette.inkSecondary,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            if (activeCode == option.code)
                              const Icon(
                                Icons.check_circle_rounded,
                                color: ProfilePalette.leafGreen,
                              ),
                          ],
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 8),
                ],
              ],
            ),
          ),
        );
      },
    );
  }

  Future<void> _confirmAndLogout() async {
    if (_isLoggingOut) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogCtx) => AlertDialog(
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: Row(
          children: [
            Icon(Icons.logout_rounded, color: Colors.red.shade700),
            const SizedBox(width: 8),
            Expanded(
              child: Text(L10n.get('Logout', 'ലോഗൗട്ട്', 'लॉगआउट', 'வெளியேறு')),
            ),
          ],
        ),
        content: Text(
          L10n.get(
            'Are you sure you want to log out of your AGRI KEY account?',
            'നിങ്ങളുടെ AGRI KEY അക്കൗണ്ടിൽ നിന്ന് ലോഗൗട്ട് ചെയ്യണമെന്ന് ഉറപ്പാണോ?',
            'क्या आप वाकई अपने AGRI KEY खाते से लॉगआउट करना चाहते हैं?',
            'உங்கள் AGRI KEY கணக்கிலிருந்து வெளியேற விரும்புகிறீர்களா?',
          ),
          style: const TextStyle(height: 1.4),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogCtx, false),
            child: Text(
              L10n.get('Cancel', 'റദ്ദാക്കുക', 'रद्द करें', 'ரத்து செய்'),
            ),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: Colors.red.shade700,
              foregroundColor: Colors.white,
            ),
            onPressed: () => Navigator.pop(dialogCtx, true),
            child: Text(L10n.get('Logout', 'ലോഗൗട്ട്', 'लॉगआउट', 'வெளியேறு')),
          ),
        ],
      ),
    );

    if (confirmed != true || !mounted) return;
    await _performLogout();
  }

  Future<void> _performLogout() async {
    setState(() => _isLoggingOut = true);
    try {
      await TokenService.logout();
      ref
          .read(authProvider.notifier)
          .setTokens(accessToken: '', refreshToken: '');
      ref.read(authProvider.notifier).setRole('');
      ref.read(authProvider.notifier).setPhoneNumber('');
      ref.read(userProvider.notifier).update(
        userName: '',
        userOccupation: '',
        farmName: '',
        mainCrop: '',
        userCrop: '',
        farmPayload: const {},
      );
      ref.read(locationProvider.notifier).update(
            userLocation: '',
            latitude: 0.0,
            longitude: 0.0,
            regionState: '',
            district: '',
          );
      ref.read(savedFarmProfileProvider.notifier).clear();
      AppState.farmerProfileId = null;
      AppState.phoneNumber = '';
      AppState.selectedRole = '';
      AppState.userName = '';
      AppState.userLocation = '';
      AppState.userOccupation = '';
      AppState.farmName = '';
      AppState.mainCrop = '';
      AppState.userCrop = '';
      AppState.farmPayload = const {};

      if (!mounted) return;
      final router = GoRouter.maybeOf(context);
      if (router != null) {
        router.go('/login');
      } else {
        Navigator.of(context).pushAndRemoveUntil(
          MaterialPageRoute(builder: (_) => const LoginScreen()),
          (_) => false,
        );
      }
    } finally {
      if (mounted) {
        setState(() => _isLoggingOut = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final userState = ref.watch(userProvider);
    final authState = ref.watch(authProvider);
    final locState = ref.watch(locationProvider);
    final currentLocale = ref.watch(localeProvider);
    final stateLanguage = ref.watch(languageProvider);
    final savedFarm = ref.watch(savedFarmProfileProvider).valueOrNull;

    final activeLangCode = switch (stateLanguage.toLowerCase()) {
      'malayalam' => 'ml',
      'hindi' => 'hi',
      'tamil' => 'ta',
      'english' =>
        currentLocale.languageCode == 'en' ? 'en' : currentLocale.languageCode,
      _ => currentLocale.languageCode,
    };

    final rawName = _firstNonEmpty([userState.userName, AppState.userName]);
    final displayName = rawName.isEmpty
        ? L10n.get('Farmer', 'കർഷകൻ', 'किसान', 'விவசாயி')
        : rawName;

    final rawRole = _firstNonEmpty([
      authState.selectedRole,
      AppState.selectedRole,
    ]);
    final rawOccupation = _firstNonEmpty([
      userState.userOccupation,
      AppState.userOccupation,
    ]);
    final roleLabel = _resolveRoleDisplay(rawRole, rawOccupation);

    final resolvedLocation = _resolveLocationDisplay(savedFarm, locState);
    final headerLocationLabel = resolvedLocation.isEmpty
        ? L10n.get(
            'Location Not Set',
            'സ്ഥലം നൽകിയിട്ടില്ല',
            'स्थान सेट नहीं है',
            'இருப்பிடம் அமைக்கப்படவில்லை',
          )
        : resolvedLocation;

    final farmName = _firstNonEmpty([
      userState.farmName,
      AppState.farmName,
      savedFarm?.plots.firstOrNull?.plotName,
    ]);

    final firstPlotCrop = savedFarm?.plots
        .expand((p) => p.cropsCurrentlyGrown)
        .map((c) => c.trim())
        .where((c) => c.isNotEmpty)
        .firstOrNull;
    final mainCrop = _firstNonEmpty([
      userState.mainCrop,
      userState.userCrop,
      AppState.mainCrop,
      AppState.userCrop,
      firstPlotCrop,
    ]);

    final landArea = _resolveLandAreaLabel(savedFarm);
    final cropCount = _resolveCropCountLabel(savedFarm, mainCrop);

    final activeLangLabel = _activeLanguageDisplay(
      activeLangCode,
      stateLanguage,
    );

    return Scaffold(
      backgroundColor: ProfilePalette.pageSurface,
      body: Stack(
        children: [
          const Positioned(
            top: 0,
            left: 0,
            right: 0,
            child: AgriculturalHeaderBackground(height: 295),
          ),
          SafeArea(
            child: SingleChildScrollView(
              padding: const EdgeInsets.fromLTRB(16, 10, 16, 28),
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 540),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      _ProfileTopBar(
                        brandTitle: 'AGRI KEY',
                        brandSubtitle: L10n.get(
                          'Your Farming Companion',
                          'നിങ്ങളുടെ കാർഷിക സഹായി',
                          'आपका कृषि साथी',
                          'உங்கள் விவசாய துணைவன்',
                        ),
                        pageTitle: L10n.get(
                          'My Profile',
                          'എന്റെ പ്രൊഫൈൽ',
                          'मेरी प्रोफ़ाइल',
                          'என் சுயவிவரம்',
                        ),
                        canPop: Navigator.of(context).canPop(),
                        onBackTap: () => Navigator.of(context).maybePop(),
                        onNotificationsTap: () {
                          Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => const AlertsScreen(),
                            ),
                          );
                        },
                      ),
                      const SizedBox(height: 22),

                      // Farmer Profile Header Card
                      ProfileHeaderCard(
                        displayName: displayName,
                        roleLabel: roleLabel,
                        locationLabel: headerLocationLabel,
                        editLabel: L10n.get(
                          'Edit',
                          'തിരുത്തുക',
                          'संपादित करें',
                          'திருத்து',
                        ),
                        onEditTap: _openEditProfile,
                      ),
                      const SizedBox(height: 14),

                      // My Farm Summary Card
                      ProfileFarmCard(
                        title: L10n.get(
                          'My Farm',
                          'എന്റെ കൃഷിയിടം',
                          'मेरा खेत',
                          'என் பண்ணை',
                        ),
                        farmNameLabel: L10n.get('Farm', 'ഫാം', 'खेत', 'பண்ணை'),
                        farmName: farmName.isEmpty ? null : farmName,
                        farmLocationLabel: L10n.get(
                          'Location',
                          'സ്ഥലം',
                          'स्थान',
                          'இடம்',
                        ),
                        farmLocation:
                            resolvedLocation.isEmpty ? null : resolvedLocation,
                        mainCropLabel: L10n.get(
                          'Main Crop',
                          'പ്രധാന വിള',
                          'मुख्य फसल',
                          'முக்கிய பயிர்',
                        ),
                        mainCrop: mainCrop.isEmpty ? null : mainCrop,
                        landAreaLabel: L10n.get(
                          'Land Area',
                          'വിസ്തൃതി',
                          'भूमि क्षेत्र',
                          'நில அளவு',
                        ),
                        landArea: landArea,
                        cropsGrownLabel: L10n.get(
                          'Crops Grown',
                          'വിളകൾ',
                          'उगाई गई फसलें',
                          'பயிர்கள்',
                        ),
                        cropCount: cropCount,
                        emptyMessage: L10n.get(
                          'Add your farm details',
                          'നിങ്ങളുടെ കൃഷിയിട വിവരങ്ങൾ ചേർക്കുക',
                          'अपने खेत का विवरण जोड़ें',
                          'உங்கள் பண்ணை விவரங்களைச் சேர்க்கவும்',
                        ),
                        addDetailsLabel: L10n.get(
                          farmName.isEmpty && mainCrop.isEmpty
                              ? 'Add'
                              : 'Update',
                          farmName.isEmpty && mainCrop.isEmpty
                              ? 'ചേർക്കുക'
                              : 'പുതുക്കുക',
                          farmName.isEmpty && mainCrop.isEmpty
                              ? 'जोड़ें'
                              : 'अपडेट करें',
                          farmName.isEmpty && mainCrop.isEmpty
                              ? 'சேர்க்கவும்'
                              : 'புதுப்பி',
                        ),
                        onAddOrEditTap: () =>
                            _openFarmDetailsOptions(savedFarm != null),
                      ),
                      const SizedBox(height: 14),

                      // Quick Action Buttons (My Orders + Help & Support)
                      LayoutBuilder(
                        builder: (context, constraints) {
                          final useVertical = constraints.maxWidth < 340 ||
                              MediaQuery.textScalerOf(context).scale(14) > 20;
                          final ordersCard = ProfileQuickActionCard(
                            icon: Icons.inventory_2_rounded,
                            iconColor: const Color(0xFFD98200),
                            surfaceColor: ProfilePalette.warmOrderSurface,
                            borderColor: ProfilePalette.warmOrderBorder,
                            title: L10n.get(
                              'My Orders',
                              'എന്റെ ഓർഡറുകൾ',
                              'मेरे ऑर्डर',
                              'என் ஆர்டர்கள்',
                            ),
                            subtitle: L10n.get(
                              'Check your purchases',
                              'നിങ്ങളുടെ വാങ്ങലുകൾ കാണുക',
                              'अपनी खरीदारी देखें',
                              'உங்கள் கொள்முதல்களைப் பார்க்கவும்',
                            ),
                            onTap: () {
                              Navigator.push(
                                context,
                                MaterialPageRoute(
                                  builder: (_) => const MyOrdersScreen(),
                                ),
                              );
                            },
                          );

                          final supportCard = ProfileQuickActionCard(
                            icon: Icons.headset_mic_rounded,
                            iconColor: ProfilePalette.leafGreen,
                            surfaceColor: const Color(0xFFECF8ED),
                            borderColor: ProfilePalette.mintBorder,
                            title: L10n.get(
                              'Help & Support',
                              'സഹായവും പിന്തുണയും',
                              'सहायता और समर्थन',
                              'உதவி & ஆதரவு',
                            ),
                            subtitle: L10n.get(
                              'Get assistance',
                              'സഹായം തേടുക',
                              'मदद प्राप्त करें',
                              'உதவி பெறுங்கள்',
                            ),
                            onTap: _openHelpSupportSheet,
                          );

                          if (useVertical) {
                            return Column(
                              children: [
                                ordersCard,
                                const SizedBox(height: 10),
                                supportCard,
                              ],
                            );
                          }
                          return Row(
                            children: [
                              Expanded(child: ordersCard),
                              const SizedBox(width: 10),
                              Expanded(child: supportCard),
                            ],
                          );
                        },
                      ),
                      const SizedBox(height: 14),

                      // Account Menu Rows
                      ProfileMenuTile(
                        icon: Icons.person_rounded,
                        title: L10n.get(
                          'My Information',
                          'എന്റെ വിവരങ്ങൾ',
                          'मेरी जानकारी',
                          'என் தகவல்கள்',
                        ),
                        subtitle: L10n.get(
                          'Name, location and farm details',
                          'പേര്, സ്ഥലം, കൃഷി വിവരങ്ങൾ',
                          'नाम, स्थान और खेत का विवरण',
                          'பெயர், இடம் மற்றும் பண்ணை விவரங்கள்',
                        ),
                        onTap: _openEditProfile,
                      ),
                      const SizedBox(height: 10),

                      ProfileMenuTile(
                        icon: Icons.translate_rounded,
                        title: L10n.get('Language', 'ഭാഷ', 'भाषा', 'மொழி'),
                        subtitle: L10n.get(
                          'Choose your preferred language',
                          'ഇഷ്ടമുള്ള ഭാഷ തിരഞ്ഞെടുക്കുക',
                          'अपनी पसंदीदा भाषा चुनें',
                          'விருப்பமான மொழியைத் தேர்ந்தெடுக்கவும்',
                        ),
                        trailingBadge: activeLangLabel,
                        onTap: () => _openLanguagePicker(activeLangCode),
                      ),
                      const SizedBox(height: 10),

                      ProfileMenuTile(
                        icon: Icons.notifications_rounded,
                        title: L10n.get(
                          'Notifications',
                          'അറിയിപ്പുകൾ',
                          'सूचनाएं',
                          'அறிவிப்புகள்',
                        ),
                        subtitle: L10n.get(
                          'Get important updates',
                          'പ്രധാന അറിയിപ്പുകൾ കാണുക',
                          'महत्वपूर्ण अपडेट प्राप्त करें',
                          'முக்கிய தகவல்களைப் பெறுங்கள்',
                        ),
                        onTap: () {
                          Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => const AlertsScreen(),
                            ),
                          );
                        },
                      ),
                      const SizedBox(height: 10),

                      ProfileMenuTile(
                        icon: Icons.settings_rounded,
                        title: L10n.get(
                          'Settings',
                          'ക്രമീകരണങ്ങൾ',
                          'सेटिंग्स',
                          'அமைப்புகள்',
                        ),
                        subtitle: L10n.get(
                          'App preferences and updates',
                          'ആപ്പ് ക്രമീകരണങ്ങളും അപ്ഡേറ്റുകളും',
                          'ऐप प्राथमिकताएं और अपडेट',
                          'செயலி அமைப்புகள் மற்றும் புதுப்பிப்புகள்',
                        ),
                        onTap: () {
                          Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => const SettingsScreen(),
                            ),
                          );
                        },
                      ),
                      const SizedBox(height: 18),

                      // Logout Button
                      OutlinedButton.icon(
                        onPressed: _isLoggingOut ? null : _confirmAndLogout,
                        icon: _isLoggingOut
                            ? SizedBox(
                                width: 18,
                                height: 18,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                  color: Colors.red.shade700,
                                ),
                              )
                            : Icon(
                                Icons.logout_rounded,
                                color: Colors.red.shade700,
                              ),
                        label: Text(
                          L10n.get('Logout', 'ലോഗൗട്ട്', 'लॉगआउट', 'வெளியேறு'),
                          style: TextStyle(
                            fontSize: 16,
                            fontWeight: FontWeight.w800,
                            color: Colors.red.shade700,
                          ),
                        ),
                        style: OutlinedButton.styleFrom(
                          backgroundColor: Colors.white,
                          minimumSize: const Size(double.infinity, 54),
                          side: BorderSide(
                            color: Colors.red.shade300,
                            width: 1.5,
                          ),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(18),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _ProfileTopBar extends StatelessWidget {
  final String brandTitle;
  final String brandSubtitle;
  final String pageTitle;
  final bool canPop;
  final VoidCallback onBackTap;
  final VoidCallback onNotificationsTap;

  const _ProfileTopBar({
    required this.brandTitle,
    required this.brandSubtitle,
    required this.pageTitle,
    required this.canPop,
    required this.onBackTap,
    required this.onNotificationsTap,
  });

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Row(
          children: [
            if (canPop)
              Material(
                color: Colors.white.withValues(alpha: 0.92),
                shape: const CircleBorder(),
                elevation: 2,
                child: IconButton(
                  onPressed: onBackTap,
                  tooltip: L10n.get('Back', 'പിന്നോട്ട്', 'पीछे', 'பின்னால்'),
                  icon: const Icon(
                    Icons.arrow_back_rounded,
                    color: ProfilePalette.forestGreen,
                  ),
                ),
              )
            else
              const SizedBox(width: 8),
            if (canPop) const SizedBox(width: 10),
            Container(
              width: 34,
              height: 34,
              decoration: BoxDecoration(
                color: Colors.white.withValues(alpha: 0.92),
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: ProfilePalette.mintBorder),
              ),
              child: ClipRRect(
                borderRadius: BorderRadius.circular(9),
                child: Image.asset(
                  'assets/images/logo.png',
                  fit: BoxFit.cover,
                  errorBuilder: (_, __, ___) => const Icon(
                    Icons.eco_rounded,
                    color: ProfilePalette.leafGreen,
                    size: 20,
                  ),
                ),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    brandTitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w900,
                      color: ProfilePalette.forestGreen,
                      letterSpacing: 0.4,
                    ),
                  ),
                  Text(
                    brandSubtitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                      color: ProfilePalette.inkSecondary,
                    ),
                  ),
                ],
              ),
            ),
            Material(
              color: Colors.white.withValues(alpha: 0.92),
              shape: const CircleBorder(),
              elevation: 2,
              child: IconButton(
                onPressed: onNotificationsTap,
                tooltip: L10n.get(
                  'Notifications',
                  'അറിയിപ്പുകൾ',
                  'सूचनाएं',
                  'அறிவிப்புகள்',
                ),
                icon: const Icon(
                  Icons.notifications_none_rounded,
                  color: ProfilePalette.forestGreen,
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 10),
        Center(
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 5),
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.78),
              borderRadius: BorderRadius.circular(20),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(
                  Icons.eco_rounded,
                  size: 16,
                  color: ProfilePalette.leafGreen,
                ),
                const SizedBox(width: 6),
                Flexible(
                  child: Text(
                    pageTitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 19,
                      fontWeight: FontWeight.w800,
                      color: ProfilePalette.forestGreen,
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}
