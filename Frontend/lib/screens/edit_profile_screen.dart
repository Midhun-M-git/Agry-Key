import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/app_state.dart';
import '../services/token_service.dart';
import '../utils/localization.dart';
import '../widgets/profile_section_widgets.dart';

class EditProfileScreen extends ConsumerStatefulWidget {
  const EditProfileScreen({super.key});

  @override
  ConsumerState<EditProfileScreen> createState() => _EditProfileScreenState();
}

class _EditProfileScreenState extends ConsumerState<EditProfileScreen> {
  final _formKey = GlobalKey<FormState>();

  late final TextEditingController nameController;
  late final TextEditingController locationController;
  late final TextEditingController occupationController;
  late final TextEditingController farmController;
  late final TextEditingController cropController;

  bool _isSaving = false;

  @override
  void initState() {
    super.initState();
    final userState = ref.read(userProvider);
    final locState = ref.read(locationProvider);

    final initialName = userState.userName.trim().isNotEmpty
        ? userState.userName
        : AppState.userName;
    final initialLocation = locState.userLocation.trim().isNotEmpty
        ? locState.userLocation
        : AppState.userLocation;
    final initialOccupation = userState.userOccupation.trim().isNotEmpty
        ? userState.userOccupation
        : AppState.userOccupation;
    final initialFarm = userState.farmName.trim().isNotEmpty
        ? userState.farmName
        : AppState.farmName;
    final initialCrop = userState.userCrop.trim().isNotEmpty
        ? userState.userCrop
        : (userState.mainCrop.trim().isNotEmpty
            ? userState.mainCrop
            : (AppState.userCrop.trim().isNotEmpty
                ? AppState.userCrop
                : AppState.mainCrop));

    nameController = TextEditingController(text: initialName);
    locationController = TextEditingController(text: initialLocation);
    occupationController = TextEditingController(text: initialOccupation);
    farmController = TextEditingController(text: initialFarm);
    cropController = TextEditingController(text: initialCrop);
  }

  @override
  void dispose() {
    nameController.dispose();
    locationController.dispose();
    occupationController.dispose();
    farmController.dispose();
    cropController.dispose();
    super.dispose();
  }

  InputDecoration _fieldDecoration({
    required String label,
    required String hint,
    required IconData icon,
  }) {
    return InputDecoration(
      labelText: label,
      hintText: hint,
      prefixIcon: Icon(icon, color: ProfilePalette.leafGreen),
      filled: true,
      fillColor: ProfilePalette.pageSurface,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: ProfilePalette.mintBorder),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(color: ProfilePalette.mintBorder),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: const BorderSide(
          color: ProfilePalette.forestGreen,
          width: 1.8,
        ),
      ),
      errorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: BorderSide(color: Colors.red.shade600),
      ),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
    );
  }

  Future<void> _saveChanges() async {
    if (_isSaving) return;
    if (!(_formKey.currentState?.validate() ?? false)) {
      return;
    }

    setState(() => _isSaving = true);
    final name = nameController.text.trim();
    final location = locationController.text.trim();
    final occupation = occupationController.text.trim();
    final farm = farmController.text.trim();
    final crop = cropController.text.trim();

    try {
      ref.read(userProvider.notifier).update(
            userName: name,
            userOccupation: occupation,
            farmName: farm,
            mainCrop: crop,
            userCrop: crop,
          );
      ref.read(locationProvider.notifier).update(userLocation: location);

      await TokenService.saveUserDetails(
        userName: name,
        userLocation: location,
        userOccupation: occupation,
        farmName: farm,
        mainCrop: crop,
        userCrop: crop,
      );

      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          backgroundColor: ProfilePalette.forestGreen,
          content: Text(
            L10n.get(
              'Profile details saved on this device.',
              'പ്രൊഫൈൽ വിവരങ്ങൾ ഈ ഉപകരണത്തിൽ സംരക്ഷിച്ചു.',
              'प्रोफ़ाइल विवरण इस डिवाइस पर सहेजे गए।',
              'சுயவிவர விவரங்கள் இந்தச் சாதனத்தில் சேமிக்கப்பட்டன.',
            ),
          ),
        ),
      );
      Navigator.pop(context);
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          backgroundColor: Colors.red.shade700,
          content: Text(
            L10n.get(
              'Could not save your changes. Please try again.',
              'മാറ്റങ്ങൾ സംരക്ഷിക്കാൻ കഴിഞ്ഞില്ല. വീണ്ടും ശ്രമിക്കുക.',
              'परिवर्तन सहेजे नहीं जा सके। कृपया पुनः प्रयास करें।',
              'மாற்றங்களைச் சேமிக்க முடியவில்லை. மீண்டும் முயற்சிக்கவும்.',
            ),
          ),
        ),
      );
    } finally {
      if (mounted) {
        setState(() => _isSaving = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);

    return Scaffold(
      backgroundColor: ProfilePalette.pageSurface,
      appBar: AppBar(
        backgroundColor: ProfilePalette.forestGreen,
        foregroundColor: Colors.white,
        elevation: 0,
        title: Text(
          L10n.get(
            'Edit Profile',
            'പ്രൊഫൈൽ തിരുത്തുക',
            'प्रोफ़ाइल संपादित करें',
            'சுயவிவரத்தைத் திருத்து',
          ),
          style: const TextStyle(
            color: Colors.white,
            fontWeight: FontWeight.w700,
          ),
        ),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 28),
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 520),
              child: Form(
                key: _formKey,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    // Farmer Details Section
                    Container(
                      padding: const EdgeInsets.all(18),
                      decoration: BoxDecoration(
                        color: ProfilePalette.cardSurface,
                        borderRadius: BorderRadius.circular(20),
                        border: Border.all(color: ProfilePalette.mintBorder),
                        boxShadow: [
                          BoxShadow(
                            color: ProfilePalette.forestGreen.withValues(
                              alpha: 0.06,
                            ),
                            blurRadius: 12,
                            offset: const Offset(0, 5),
                          ),
                        ],
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Container(
                                padding: const EdgeInsets.all(8),
                                decoration: BoxDecoration(
                                  color: ProfilePalette.mintAccent,
                                  borderRadius: BorderRadius.circular(10),
                                ),
                                child: const Icon(
                                  Icons.person_outline_rounded,
                                  color: ProfilePalette.leafGreen,
                                  size: 20,
                                ),
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Text(
                                  L10n.get(
                                    'Personal Details',
                                    'വ്യക്തിഗത വിവരങ്ങൾ',
                                    'व्यक्तिगत विवरण',
                                    'தனிப்பட்ட விவரங்கள்',
                                  ),
                                  style: const TextStyle(
                                    fontSize: 17,
                                    fontWeight: FontWeight.w800,
                                    color: ProfilePalette.inkPrimary,
                                  ),
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 16),
                          TextFormField(
                            controller: nameController,
                            textInputAction: TextInputAction.next,
                            textCapitalization: TextCapitalization.words,
                            decoration: _fieldDecoration(
                              label: L10n.get('Name', 'പേര്', 'नाम', 'பெயர்'),
                              hint: L10n.get(
                                'Enter your full name',
                                'നിങ്ങളുടെ പേര് നൽകുക',
                                'अपना पूरा नाम दर्ज करें',
                                'உங்கள் முழுப் பெயரை உள்ளிடவும்',
                              ),
                              icon: Icons.badge_outlined,
                            ),
                            validator: (value) {
                              if (value == null || value.trim().isEmpty) {
                                return L10n.get(
                                  'Please enter your name',
                                  'ദയവായി നിങ്ങളുടെ പേര് നൽകുക',
                                  'कृपया अपना नाम दर्ज करें',
                                  'தயவுசெய்து உங்கள் பெயரை உள்ளிடவும்',
                                );
                              }
                              return null;
                            },
                          ),
                          const SizedBox(height: 14),
                          TextFormField(
                            controller: locationController,
                            textInputAction: TextInputAction.next,
                            textCapitalization: TextCapitalization.words,
                            decoration: _fieldDecoration(
                              label: L10n.get(
                                'Location',
                                'സ്ഥലം',
                                'स्थान',
                                'இடம்',
                              ),
                              hint: L10n.get(
                                'Village, District, State',
                                'ഗ്രാമം, ജില്ല, സംസ്ഥാനം',
                                'गाँव, जिला, राज्य',
                                'கிராமம், மாவட்டம், மாநிலம்',
                              ),
                              icon: Icons.location_on_outlined,
                            ),
                          ),
                          const SizedBox(height: 14),
                          TextFormField(
                            controller: occupationController,
                            textInputAction: TextInputAction.next,
                            textCapitalization: TextCapitalization.words,
                            decoration: _fieldDecoration(
                              label: L10n.get(
                                'Occupation',
                                'തൊഴിൽ',
                                'व्यवसाय',
                                'தொழில்',
                              ),
                              hint: L10n.get(
                                'e.g. Farmer, Dairy Producer',
                                'ഉദാ: കർഷകൻ',
                                'उदा. किसान',
                                'எ.கா. விவசாயி',
                              ),
                              icon: Icons.work_outline_rounded,
                            ),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 14),

                    // Farm Information Section
                    Container(
                      padding: const EdgeInsets.all(18),
                      decoration: BoxDecoration(
                        color: ProfilePalette.cardSurface,
                        borderRadius: BorderRadius.circular(20),
                        border: Border.all(color: ProfilePalette.mintBorder),
                        boxShadow: [
                          BoxShadow(
                            color: ProfilePalette.forestGreen.withValues(
                              alpha: 0.06,
                            ),
                            blurRadius: 12,
                            offset: const Offset(0, 5),
                          ),
                        ],
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Container(
                                padding: const EdgeInsets.all(8),
                                decoration: BoxDecoration(
                                  color: ProfilePalette.mintAccent,
                                  borderRadius: BorderRadius.circular(10),
                                ),
                                child: const Icon(
                                  Icons.agriculture_rounded,
                                  color: ProfilePalette.leafGreen,
                                  size: 20,
                                ),
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Text(
                                  L10n.get(
                                    'Farm Details',
                                    'കൃഷിയിട വിവരങ്ങൾ',
                                    'खेत का विवरण',
                                    'பண்ணை விவரங்கள்',
                                  ),
                                  style: const TextStyle(
                                    fontSize: 17,
                                    fontWeight: FontWeight.w800,
                                    color: ProfilePalette.inkPrimary,
                                  ),
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 16),
                          TextFormField(
                            controller: farmController,
                            textInputAction: TextInputAction.next,
                            textCapitalization: TextCapitalization.words,
                            decoration: _fieldDecoration(
                              label: L10n.get(
                                'Farm Name',
                                'ഫാം നാമം',
                                'फार्म का नाम',
                                'பண்ணை பெயர்',
                              ),
                              hint: L10n.get(
                                'Enter your farm name',
                                'ഫാമിന്റെ പേര് നൽകുക',
                                'अपने खेत का नाम लिखें',
                                'பண்ணை பெயரை உள்ளிடவும்',
                              ),
                              icon: Icons.home_work_outlined,
                            ),
                          ),
                          const SizedBox(height: 14),
                          TextFormField(
                            controller: cropController,
                            textInputAction: TextInputAction.done,
                            textCapitalization: TextCapitalization.words,
                            decoration: _fieldDecoration(
                              label: L10n.get('Crop', 'വിള', 'फसल', 'பயிர்'),
                              hint: L10n.get(
                                'e.g. Paddy, Coconut, Banana',
                                'ഉദാ: നെല്ല്, തെങ്ങ്, വാഴ',
                                'उदा. धान, नारियल, केला',
                                'எ.கா. நெல், தென்னை, வாழை',
                              ),
                              icon: Icons.grass_rounded,
                            ),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 12),

                    // Honest device-local persistence note
                    Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 6),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Icon(
                            Icons.info_outline_rounded,
                            size: 16,
                            color: ProfilePalette.inkSecondary,
                          ),
                          const SizedBox(width: 6),
                          Expanded(
                            child: Text(
                              L10n.get(
                                'These profile details are saved locally on your device.',
                                'ഈ വിവരങ്ങൾ നിങ്ങളുടെ ഉപകരണത്തിൽ പ്രാദേശികമായി സൂക്ഷിക്കുന്നു.',
                                'ये विवरण आपके डिवाइस पर स्थानीय रूप से सहेजे जाते हैं।',
                                'இந்த விவரங்கள் உங்கள் சாதனத்தில் உள்ளூரில் சேமிக்கப்படும்.',
                              ),
                              style: const TextStyle(
                                fontSize: 12.5,
                                color: ProfilePalette.inkSecondary,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 18),

                    ElevatedButton.icon(
                      onPressed: _isSaving ? null : _saveChanges,
                      icon: _isSaving
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(
                                strokeWidth: 2,
                                color: Colors.white,
                              ),
                            )
                          : const Icon(Icons.check_circle_outline_rounded),
                      label: Text(
                        L10n.get(
                          'Save Changes',
                          'മാറ്റങ്ങൾ സംരക്ഷിക്കുക',
                          'परिवर्तन सहेजें',
                          'மாற்றங்களைச் சேமிக்கவும்',
                        ),
                        style: const TextStyle(
                          fontSize: 16,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      style: ElevatedButton.styleFrom(
                        backgroundColor: ProfilePalette.forestGreen,
                        foregroundColor: Colors.white,
                        minimumSize: const Size(double.infinity, 54),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(16),
                        ),
                        elevation: 2,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
