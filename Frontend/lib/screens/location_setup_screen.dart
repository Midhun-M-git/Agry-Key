import 'package:flutter/material.dart';
import '../utils/localization.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../services/location_service.dart';
import 'package:geocoding/geocoding.dart';
import 'package:latlong2/latlong.dart';

import '../core/app_state.dart';
import '../core/locale_provider.dart';
import '../services/token_service.dart';
import '../widgets/voice_text_field.dart';
import 'buyer_dashboard_screen.dart';
import 'farm_map_measurement_screen.dart';

class LocationSetupScreen extends ConsumerStatefulWidget {
  const LocationSetupScreen({super.key});

  @override
  ConsumerState<LocationSetupScreen> createState() => _LocationSetupScreenState();
}

class _LocationSetupScreenState extends ConsumerState<LocationSetupScreen> {
  final TextEditingController locationController = TextEditingController();

  bool isLoading = false;
  String _detectedState = '';
  bool _showLanguagePrompt = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) getCurrentLocation();
    });
  }

  Future<void> getCurrentLocation() async {
    if (isLoading) return;
    final originalText = locationController.text;
    setState(() => isLoading = true);
    try {
      final position = await LocationService.getCurrentLocation();
      if (!mounted || locationController.text != originalText) return;
      if (position == null) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(
          L10n.get('Check GPS and location permission, or type your village.',
              'GPS അനുമതി പരിശോധിക്കുക അല്ലെങ്കിൽ സ്ഥലം നൽകുക.'),
        )));
        return;
      }
      final placemarks = await placemarkFromCoordinates(
        position.latitude, position.longitude,
      ).timeout(const Duration(seconds: 4));
      if (!mounted || locationController.text != originalText) return;
      if (placemarks.isEmpty) throw StateError('No address');

      Placemark place = placemarks.first;
      String district = place.subAdministrativeArea?.isNotEmpty == true
          ? place.subAdministrativeArea!
          : (place.locality?.isNotEmpty == true ? place.locality! : "");
      String state = place.administrativeArea ?? "";
      if (district.isEmpty || state.isEmpty) throw StateError('Incomplete address');
      final detectedLocation = [district, state, place.country]
          .whereType<String>().where((part) => part.isNotEmpty).join(', ');

      setState(() {
        locationController.text = detectedLocation;
        _detectedState = state;
        _showLanguagePrompt = true;
      });

      ref.read(locationProvider.notifier).update(
            userLocation: detectedLocation,
            latitude: position.latitude,
            longitude: position.longitude,
            regionState: state,
            district: district,
          );

      AppState.userLatitude = position.latitude;
      AppState.userLongitude = position.longitude;
      AppState.latitude = position.latitude;
      AppState.longitude = position.longitude;
      AppState.district = district;
      AppState.state = state;
    } catch (_) {
      if (!mounted || locationController.text != originalText) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(
        L10n.get('GPS found your position. Enter your village or retry the address lookup.',
            'GPS സ്ഥാനം കണ്ടെത്തി. സ്ഥലപ്പേര് നൽകുക അല്ലെങ്കിൽ വീണ്ടും ശ്രമിക്കുക.'),
      )));
    } finally {
      if (mounted) setState(() => isLoading = false);
    }
  }

  Future<bool> _resolveFarmMapCoordinates() async {
    final query = locationController.text.trim();
    final isSameLocation =
        query.toLowerCase() == AppState.userLocation.trim().toLowerCase();
    if (isSameLocation && AppState.latitude != 0 && AppState.longitude != 0) {
      return true;
    }

    try {
      final matches = await locationFromAddress(query);
      if (matches.isEmpty) return false;
      final latitude = matches.first.latitude;
      final longitude = matches.first.longitude;
      final placemarks = await placemarkFromCoordinates(latitude, longitude);
      final place = placemarks.isNotEmpty ? placemarks.first : null;
      final district = place?.subAdministrativeArea?.trim().isNotEmpty == true
          ? place!.subAdministrativeArea!.trim()
          : (place?.locality ?? '').trim();
      final state = (place?.administrativeArea ?? '').trim();
      if (district.isEmpty || state.isEmpty) return false;

      if (!mounted || locationController.text.trim() != query) return false;
      AppState.latitude = latitude;
      AppState.longitude = longitude;
      AppState.userLatitude = latitude;
      AppState.userLongitude = longitude;
      AppState.district = district;
      AppState.state = state;
      ref.read(locationProvider.notifier).update(
            userLocation: query,
            latitude: latitude,
            longitude: longitude,
            regionState: state,
            district: district,
          );
      return true;
    } catch (e) {
      debugPrint('Manual farm location geocoding failed: $e');
      return false;
    }
  }

  @override
  void dispose() {
    locationController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext buildContext) {
    AppState.watchAll(ref);

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      body: Stack(
        children: [
          SafeArea(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(20),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  LinearProgressIndicator(
                    value: 1,
                    color: Colors.green,
                    backgroundColor: Colors.grey.shade300,
                  ),
                  const SizedBox(height: 25),
                  Container(
                    height: 100,
                    width: 100,
                    decoration: BoxDecoration(
                      color: Colors.green.shade100,
                      shape: BoxShape.circle,
                    ),
                    child: const Icon(
                      Icons.location_on,
                      color: Colors.green,
                      size: 55,
                    ),
                  ),
                  const SizedBox(height: 20),
                  Text(
                    L10n.get(
                      "Choose Your Location",
                      "നിങ്ങളുടെ സ്ഥലം തിരഞ്ഞെടുക്കുക",
                      "अपना स्थान चुनें",
                      "உங்கள் இருப்பிடத்தைத் தேர்ந்தெடுக்கவும்",
                    ),
                    textAlign: TextAlign.center,
                    style: const TextStyle(
                      fontSize: 24,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  const SizedBox(height: 10),
                  Text(
                    L10n.get(
                      "Weather, market prices and AI recommendations need your location.",
                      "കാലാവസ്ഥ, മാർക്കറ്റ് വില, AI ശുപാർശകൾക്കായി നിങ്ങളുടെ സ്ഥലം ആവശ്യമാണ്.",
                      "मौसम, बाजार मूल्य और AI सिफारिशों के लिए आपका स्थान आवश्यक है।",
                      "வானிலை, சந்தை விலை மற்றும் AI பரிந்துரைகளுக்கு உங்கள் இருப்பிடம் தேவை.",
                    ),
                    textAlign: TextAlign.center,
                    style: const TextStyle(
                      color: Colors.grey,
                    ),
                  ),
                  const SizedBox(height: 30),
                  Card(
                    elevation: 4,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(
                        20,
                      ),
                    ),
                    child: Padding(
                      padding: const EdgeInsets.all(
                        20,
                      ),
                      child: Column(
                        children: [
                          SizedBox(
                            width: double.infinity,
                            height: 55,
                            child: ElevatedButton.icon(
                              onPressed: isLoading ? null : getCurrentLocation,
                              icon: const Icon(
                                Icons.my_location,
                              ),
                              label: Text(
                                isLoading
                                    ? "Loading..."
                                    : L10n.get(
                                        "Use GPS Location",
                                        "GPS സ്ഥലം ഉപയോഗിക്കുക",
                                        "GPS स्थान उपयोग करें",
                                        "GPS இருப்பிடத்தைப் பயன்படுத்தவும்",
                                      ),
                              ),
                            ),
                          ),
                          const SizedBox(
                            height: 20,
                          ),
                          VoiceTextField(
                            controller: locationController,
                            hintText: L10n.get(
                              "Enter Location",
                              "സ്ഥലം നൽകുക",
                              "स्थान दर्ज करें",
                              "இருப்பிடத்தை உள்ளிடவும்",
                            ),
                          ),
                          const SizedBox(
                            height: 15,
                          ),
                          Card(
                            color: Colors.green.shade50,
                            child: Padding(
                              padding: const EdgeInsets.all(12),
                              child: Row(
                                children: [
                                  const Icon(
                                    Icons.info,
                                    color: Colors.green,
                                  ),
                                  const SizedBox(
                                    width: 10,
                                  ),
                                  Expanded(
                                    child: Text(
                                      L10n.get(
                                        "Your location helps AGRI KEY provide accurate weather, market and crop recommendations.",
                                        "നിങ്ങളുടെ സ്ഥലം AGRI KEYയ്ക്ക് കൃത്യമായ കാലാവസ്ഥയും മാർക്കറ്റ് വിവരങ്ങളും നൽകാൻ സഹായിക്കുന്നു.",
                                        "आपका स्थान AGRI KEY को सटीक मौसम और बाजार जानकारी देने में मदद करता है।",
                                        "உங்கள் இருப்பிடம் AGRI KEYக்கு துல்லியமான தகவல்களை வழங்க உதவுகிறது.",
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                          const SizedBox(
                            height: 20,
                          ),
                          SizedBox(
                            width: double.infinity,
                            height: 55,
                            child: ElevatedButton.icon(
                              onPressed: isLoading ? null : () async {
                                if (locationController.text.trim().isEmpty) {
                                  ScaffoldMessenger.of(context).showSnackBar(
                                    SnackBar(
                                      content: Text(
                                        L10n.get(
                                          "Please enter location",
                                          "ദയവായി സ്ഥലം നൽകുക",
                                          "कृपया स्थान दर्ज करें",
                                          "இருப்பிடத்தை உள்ளிடவும்",
                                        ),
                                      ),
                                    ),
                                  );
                                  return;
                                }

                                if (ref.read(userProvider).userOccupation !=
                                    'Buyer') {
                                  setState(() => isLoading = true);
                                  final resolved =
                                      await _resolveFarmMapCoordinates();
                                  if (!mounted) return;
                                  setState(() => isLoading = false);
                                  if (!resolved) {
                                    if (!mounted) return;
                                    ScaffoldMessenger.of(context).showSnackBar(
                                      const SnackBar(
                                        content: Text(
                                            'Could not verify this place. Use GPS or enter a town, district, and state.'),
                                      ),
                                    );
                                    return;
                                  }
                                }

                                try {
                                  ref.read(locationProvider.notifier).update(
                                        userLocation:
                                            locationController.text.trim(),
                                      );

                                  await TokenService.saveLocationConfirmed(
                                      true);
                                  await TokenService.saveUserDetails(
                                    userLocation:
                                        locationController.text.trim(),
                                    latitude: AppState.latitude,
                                    longitude: AppState.longitude,
                                    district: AppState.district,
                                    state: AppState.state,
                                  );
                                } catch (e) {
                                  debugPrint('Location save error: $e');
                                  if (mounted) {
                                    ScaffoldMessenger.of(context).showSnackBar(
                                      SnackBar(
                                          content: Text(
                                              'Could not save location: $e')),
                                    );
                                  }
                                  return;
                                }

                                if (!mounted) return;

                                if (ref.read(userProvider).userOccupation ==
                                    "Buyer") {
                                  Navigator.pushReplacement(
                                    context,
                                    MaterialPageRoute(
                                      builder: (context) =>
                                          const BuyerDashboardScreen(),
                                    ),
                                  );
                                } else {
                                  final centerLat = AppState.latitude;
                                  final centerLng = AppState.longitude;
                                  if (centerLat == 0 || centerLng == 0) return;
                                  final plotResult = await Navigator.push<
                                      FarmMapMeasurementResult>(
                                    context,
                                    MaterialPageRoute(
                                      builder: (context) =>
                                          FarmMapMeasurementScreen(
                                        plotName: 'Main Plot',
                                        initialCenter:
                                            LatLng(centerLat, centerLng),
                                        saveDirectlyToBackend: true,
                                      ),
                                    ),
                                  );
                                  if (!mounted) return;
                                  if (plotResult?.farmerConfirmed == true) {
                                    // Location setup is itself pushed over the
                                    // dashboard. Pop it so we reveal that route.
                                    Navigator.pop(context);
                                  }
                                }
                              },
                              icon: const Icon(
                                Icons.check,
                              ),
                              label: Text(
                                L10n.get(
                                  "Finish Setup",
                                  "സജ്ജീകരണം പൂർത്തിയാക്കുക",
                                  "सेटअप पूरा करें",
                                  "அமைப்பை முடிக்கவும்",
                                ),
                              ),
                              style: ElevatedButton.styleFrom(
                                backgroundColor: Colors.green,
                                foregroundColor: Colors.white,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
          if (_showLanguagePrompt) _buildLanguagePromptDialog(),
        ],
      ),
    );
  }

  Future<void> _showLanguagePicker() async {
    final selected = await showDialog<String>(
      context: context,
      builder: (dialogContext) => SimpleDialog(
        title: const Text('Choose your language'),
        children: [
          SimpleDialogOption(
              onPressed: () => Navigator.pop(dialogContext, 'en'),
              child: const Text('English')),
          SimpleDialogOption(
              onPressed: () => Navigator.pop(dialogContext, 'ml'),
              child: const Text('Malayalam')),
          SimpleDialogOption(
              onPressed: () => Navigator.pop(dialogContext, 'hi'),
              child: const Text('Hindi')),
          SimpleDialogOption(
              onPressed: () => Navigator.pop(dialogContext, 'ta'),
              child: const Text('Tamil')),
        ],
      ),
    );
    if (selected == null || !mounted) return;
    await ref.read(localeProvider.notifier).setLocale(Locale(selected));
    if (mounted) setState(() => _showLanguagePrompt = false);
  }

  Widget _buildLanguagePromptDialog() {
    final detectedLang = L10n.detectLanguageFromState(_detectedState);
    final langName = detectedLang == 'ml'
        ? 'Malayalam'
        : (detectedLang == 'ta' ? 'Tamil' : 'English');
    final stateName =
        _detectedState.contains('Kerala') ? 'Keralam' : _detectedState;
    final districtName =
        AppState.district.isNotEmpty ? AppState.district : 'your area';

    return Container(
      color: Colors.black54,
      child: Center(
        child: Card(
          shape:
              RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(Icons.location_on, color: Colors.green, size: 48),
                const SizedBox(height: 16),
                Text(
                  "LOCATION DETECTED",
                  style: TextStyle(
                      fontSize: 14,
                      fontWeight: FontWeight.bold,
                      color: Colors.grey.shade600),
                ),
                const SizedBox(height: 8),
                Text(
                  "$districtName, $stateName",
                  style: const TextStyle(
                      fontSize: 18, fontWeight: FontWeight.bold),
                ),
                const SizedBox(height: 16),
                Text(
                  L10n.get(
                    "You appear to be in $stateName. Switch Agry-Key & voice replies to ($langName)?",
                    "നിങ്ങൾ $stateName-ലാണെന്ന് തോന്നുന്നു. Agry-Key-ഉം ശബ്ദ മറുപാടുകളും ($langName-ലേക്ക്) മാറ്റണോ?",
                    "आप $stateName में प्रतीत होते हैं। Agry-Key और आवाज़ उत्तरों को ($langName) में बदलें?",
                    "நீங்கள் $stateName-ல் இருப்பதாகத் தெரிகிறது. Agry-Key மற்றும் குரல் பதில்களை ($langName) மாற்றவா?",
                  ),
                  textAlign: TextAlign.center,
                  style: const TextStyle(fontSize: 14),
                ),
                const SizedBox(height: 20),
                Row(
                  children: [
                    Expanded(
                      child: ElevatedButton(
                        style: ElevatedButton.styleFrom(
                          backgroundColor: Colors.green,
                          foregroundColor: Colors.white,
                          padding: const EdgeInsets.symmetric(vertical: 12),
                        ),
                        onPressed: () async {
                          await ref.read(localeProvider.notifier).setLocale(
                                Locale(detectedLang),
                              );
                          if (mounted) {
                            setState(() => _showLanguagePrompt = false);
                          }
                        },
                        child: Text(
                          L10n.get(
                            "Yes, $langName is enough",
                            "അതെ, $langName മതിയാണ്",
                            "हाँ, $langName पर्याप्त है",
                            "ஆமாம், $langName போதுமானது",
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: OutlinedButton(
                        style: OutlinedButton.styleFrom(
                          foregroundColor: Colors.green,
                          padding: const EdgeInsets.symmetric(vertical: 12),
                        ),
                        onPressed: () async {
                          await ref
                              .read(localeProvider.notifier)
                              .setLocale(const Locale('en'));
                          if (mounted) {
                            setState(() => _showLanguagePrompt = false);
                          }
                        },
                        child: Text(
                          L10n.get(
                            "Continue in English",
                            "ഇംഗ്ലീഷിൽ തുടരുക",
                            "अंग्रेज़ी में जारी रखें",
                            "ஆங்கிலத்தில் தொடரவும்",
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                TextButton(
                  onPressed: _showLanguagePicker,
                  child: Text(
                    L10n.get(
                      "Choose another language",
                      "മറ്റൊരു ഭാഷ തിരഞ്ഞെടുക്കുക",
                      "दूसरी भाषा चुनें",
                      "மற்றொரு மொழியைத் தேர்ந்தெடுக்கவும்",
                    ),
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
