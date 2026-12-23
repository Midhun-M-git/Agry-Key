import '../widgets/voice_text_field.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geocoding/geocoding.dart';
import '../services/location_service.dart';
import 'package:go_router/go_router.dart';
import 'package:latlong2/latlong.dart';

import '../core/app_state.dart';
import '../core/locale_provider.dart';
import '../i18n/translations.dart';
import '../services/api_service.dart';
import '../services/token_service.dart';
import '../services/tts_service.dart';
import 'farm_map_measurement_screen.dart';

class _DetectedFarmLocation {
  final double latitude;
  final double longitude;
  final double? accuracyMeters;
  final String locality;
  final String district;
  final String state;
  final String formattedAddress;
  final String recommendedLanguage;

  const _DetectedFarmLocation({
    required this.latitude,
    required this.longitude,
    required this.accuracyMeters,
    required this.locality,
    required this.district,
    required this.state,
    required this.formattedAddress,
    required this.recommendedLanguage,
  });

  String get label => [locality, district, state]
      .where((part) => part.trim().isNotEmpty)
      .toSet()
      .join(', ');
}

class GpsLanguageConfirmationScreen extends ConsumerStatefulWidget {
  const GpsLanguageConfirmationScreen({super.key});

  @override
  ConsumerState<GpsLanguageConfirmationScreen> createState() =>
      _GpsLanguageConfirmationScreenState();
}

class _GpsLanguageConfirmationScreenState
    extends ConsumerState<GpsLanguageConfirmationScreen> {
  final TextEditingController _searchController = TextEditingController();
  _DetectedFarmLocation? _detected;
  bool _loadingGps = true;
  bool _searching = false;
  bool _showSearch = false;
  bool _showLanguages = false;
  List<Map<String, dynamic>> _placeResults = const [];
  String? _error;

  static const _green = Color(0xFF2E7D32);
  static const _deepGreen = Color(0xFF1B5E20);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _detectGps());
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _detectGps() async {
    if (!mounted) return;
    setState(() {
      _loadingGps = true;
      _error = null;
    });
    try {
      final position = await LocationService.getCurrentLocation();
      if (!mounted) return;
      if (position == null) {
        setState(() {
          _loadingGps = false;
          _error =
              'Check location services and permission, then retry GPS or search for your village.';
        });
        return;
      }
      await _resolveCoordinates(
        position.latitude,
        position.longitude,
        accuracy: position.accuracy,
      );
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _loadingGps = false;
        _error =
            'GPS could not detect your farm. Retry or search your village/district.';
      });
      debugPrint('[GpsLanguageStage] GPS detection failed: $error');
    }
  }

  Future<void> _resolveCoordinates(
    double latitude,
    double longitude, {
    double? accuracy,
    Map<String, dynamic>? selectedPlace,
  }) async {
    String locality = selectedPlace?['locality']?.toString() ?? '';
    String district = selectedPlace?['district']?.toString() ?? '';
    String state = selectedPlace?['state']?.toString() ?? '';
    String recommendedLanguage = 'en';

    // Android emulators commonly report a Silicon Valley test location. Do
    // not let a non-India fix overwrite the farmer's regional language or
    // send the first-run map to a location outside the supported service area.
    if (latitude < 6.0 ||
        latitude > 38.0 ||
        longitude < 68.0 ||
        longitude > 98.0) {
      if (!mounted) return;
      setState(() {
        _loadingGps = false;
        _error =
            'GPS returned a location outside India. Search for your farm or set the emulator location to India.';
        _detected = null;
      });
      return;
    }

    if (selectedPlace == null) {
      try {
        final places = await placemarkFromCoordinates(latitude, longitude)
            .timeout(const Duration(seconds: 3));
        if (places.isNotEmpty) {
          final place = places.first;
          locality = place.locality?.trim() ?? '';
          district = place.subAdministrativeArea?.trim() ?? '';
          state = place.administrativeArea?.trim() ?? '';
        }
      } catch (_) {
        debugPrint('[GpsLanguageStage] Device address lookup unavailable');
      }
    }
    if (district.isEmpty || state.isEmpty) {
      Future<Map<String, dynamic>> lookup(
          Future<Map<String, dynamic>> call) async {
        try {
          final data = await call.timeout(const Duration(seconds: 4));
          if (data['success'] != false && data['is_fallback'] != true) {
            return data;
          }
        } catch (_) {
          debugPrint('[GpsLanguageStage] Regional lookup unavailable');
        }
        return {};
      }

      final results = await Future.wait([
        lookup(ApiService.reverseGeocode(
            latitude: latitude, longitude: longitude)),
        lookup(ApiService.detectLanguage(
            latitude: latitude, longitude: longitude)),
      ]);
      for (final result in results) {
        if (locality.isEmpty) locality = (result['locality'] ?? '').toString();
        if (district.isEmpty) district = (result['district'] ?? '').toString();
        if (state.isEmpty) state = (result['state'] ?? '').toString();
      }
      recommendedLanguage = _supportedLanguage(
          (results.last['regional_language_code'] ?? 'en').toString());
    }
    if (!mounted) return;
    if (recommendedLanguage == 'en') {
      recommendedLanguage = _languageForState(state);
    }
    final address = [locality, district, state]
        .where((part) => part.trim().isNotEmpty)
        .toSet()
        .join(', ');
    final detected = _DetectedFarmLocation(
      latitude: latitude,
      longitude: longitude,
      accuracyMeters: accuracy,
      locality: locality,
      district: district,
      state: state,
      formattedAddress: address.isEmpty
          ? '${latitude.toStringAsFixed(5)}, ${longitude.toStringAsFixed(5)}'
          : address,
      recommendedLanguage: recommendedLanguage,
    );
    _applyLocation(detected);
    setState(() {
      _detected = detected;
      _loadingGps = false;
      _error = null;
      _showSearch = false;
    });
  }

  void _applyLocation(_DetectedFarmLocation location) {
    final label =
        location.label.isNotEmpty ? location.label : location.formattedAddress;
    ref.read(locationProvider.notifier).update(
          userLocation: label,
          latitude: location.latitude,
          longitude: location.longitude,
          regionState: location.state,
          district: location.district,
        );
    AppState.latitude = location.latitude;
    AppState.longitude = location.longitude;
    AppState.userLatitude = location.latitude;
    AppState.userLongitude = location.longitude;
    AppState.farmLatitude = location.latitude;
    AppState.farmLongitude = location.longitude;
    AppState.district = location.district;
    AppState.state = location.state;
    AppState.userLocation = label;
  }

  Future<void> _searchLocation() async {
    final query = _searchController.text.trim();
    if (query.length < 2) return;
    setState(() {
      _searching = true;
      _error = null;
      _placeResults = const [];
    });
    try {
      final matches = await ApiService.searchPlaces(query);
      if (!mounted) return;
      setState(() {
        _placeResults = matches;
        if (matches.isEmpty) {
          _error = 'No matching place found. Try a village, town, or district.';
        }
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _searching = false;
        _error = 'Could not find that place. Try a village, town, or district.';
      });
      debugPrint('[GpsLanguageStage] Place search failed: $error');
    } finally {
      if (mounted) setState(() => _searching = false);
    }
  }

  String _supportedLanguage(String code) =>
      supportedLanguages.any((language) => language.code == code) ? code : 'en';

  String _languageForState(String state) {
    final normalized = state.toLowerCase();
    if (normalized.contains('kerala') || normalized.contains('keralam')) {
      return 'ml';
    }
    if (normalized.contains('tamil')) {
      return 'ta';
    }
    if (normalized.contains('karnataka')) return 'kn';
    if (normalized.contains('andhra') || normalized.contains('telangana')) {
      return 'te';
    }
    if (normalized.contains('maharashtra')) return 'mr';
    if (normalized.contains('gujarat')) return 'gu';
    if (normalized.contains('west bengal')) return 'bn';
    if (normalized.contains('punjab')) return 'pa';
    if (normalized.contains('odisha')) return 'or';
    if (normalized.contains('haryana') ||
        normalized.contains('punjab') ||
        normalized.contains('rajasthan') ||
        normalized.contains('uttar pradesh')) {
      return 'hi';
    }
    return 'en';
  }

  String _languageName(String code) => supportedLanguages
      .firstWhere(
        (language) => language.code == code,
        orElse: () => supportedLanguages.first,
      )
      .nativeName;

  Future<void> _continueToMap(String languageCode) async {
    final location = _detected;
    if (location == null) return;
    setState(() => _loadingGps = true);
    try {
      await ref.read(localeProvider.notifier).setLocale(Locale(languageCode));
      _applyLocation(location);
      await TokenService.saveLocationConfirmed(true);
      await TokenService.saveUserDetails(
        userLocation: location.label.isNotEmpty
            ? location.label
            : location.formattedAddress,
        latitude: location.latitude,
        longitude: location.longitude,
        state: location.state,
        district: location.district,
      );
      if (!mounted) return;

      final result = await Navigator.push<FarmMapMeasurementResult>(
        context,
        MaterialPageRoute(
          builder: (_) => FarmMapMeasurementScreen(
            plotName: 'Main Plot',
            locationLabel: location.label,
            initialCenter: LatLng(location.latitude, location.longitude),
            saveDirectlyToBackend: true,
          ),
        ),
      );
      if (!mounted) return;
      if (result?.farmerConfirmed == true) context.go('/dashboard');
    } catch (error) {
      if (!mounted) return;
      setState(
          () => _error = 'Could not continue to the map. Please try again.');
      debugPrint('[GpsLanguageStage] Could not continue: $error');
    } finally {
      if (mounted) setState(() => _loadingGps = false);
    }
  }

  Future<void> _speakLanguagePrompt() async {
    final place = _detected?.label ?? '';
    final language = _detected?.recommendedLanguage ?? 'en';
    await TTSService.speak(
      language == 'ml'
          ? '$place. അഗ്രികീയും ശബ്ദ മറുപടികളും മലയാളത്തിലേക്ക് മാറ്റണോ?'
          : 'Detected location: $place. Choose your language to continue.',
      language: language,
    );
  }

  @override
  Widget build(BuildContext context) {
    final phone = ref.watch(authProvider).phoneNumber;
    final location = _detected;
    final suggestedLanguage = location?.recommendedLanguage ?? 'en';
    final isRegionalSuggestion = suggestedLanguage != 'en';

    return Scaffold(
      backgroundColor: const Color(0xFFF8FBF5),
      appBar: AppBar(
        backgroundColor: _green,
        foregroundColor: Colors.white,
        titleSpacing: 16,
        title: const Text('സ്ഥലവും ഭാഷയും',
            style: TextStyle(fontSize: 17, fontWeight: FontWeight.bold)),
        actions: [
          if (phone.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(right: 16),
              child: Center(
                  child: Text(phone,
                      style: const TextStyle(
                          fontSize: 12, color: Colors.white70))),
            ),
        ],
      ),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 480),
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: Card(
              elevation: 3,
              color: Colors.white,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(20),
                side: const BorderSide(color: Color(0xFFDDF1DF)),
              ),
              child: Padding(
                padding: const EdgeInsets.all(22),
                child: _loadingGps && location == null
                    ? const SizedBox(
                        height: 300,
                        child: Center(
                            child: CircularProgressIndicator(color: _green)),
                      )
                    : location == null
                        ? _buildSearchFallback()
                        : _buildDetectedLocation(
                            location, suggestedLanguage, isRegionalSuggestion),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildDetectedLocation(
    _DetectedFarmLocation location,
    String suggestedLanguage,
    bool isRegionalSuggestion,
  ) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(
                  color: Colors.green.shade50,
                  borderRadius: BorderRadius.circular(13)),
              child: const Icon(Icons.location_on_outlined, color: _green),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('LOCATION DETECTED',
                      style: TextStyle(
                          fontSize: 12,
                          color: _green,
                          fontWeight: FontWeight.w600,
                          letterSpacing: .4)),
                  const SizedBox(height: 3),
                  Text(
                      location.label.isNotEmpty
                          ? location.label
                          : location.formattedAddress,
                      style: const TextStyle(
                          fontSize: 19,
                          fontWeight: FontWeight.w700,
                          height: 1.3)),
                  const SizedBox(height: 4),
                  Text(
                    'GPS ${location.latitude.toStringAsFixed(5)}, ${location.longitude.toStringAsFixed(5)}${location.accuracyMeters == null ? '' : ' · ±${location.accuracyMeters!.round()}m'}',
                    style: const TextStyle(fontSize: 11, color: Colors.black54),
                  ),
                ],
              ),
            ),
          ],
        ),
        const Padding(
            padding: EdgeInsets.symmetric(vertical: 18),
            child: Divider(height: 1)),
        Row(
          children: [
            const Icon(Icons.language, color: _green),
            const SizedBox(width: 9),
            Expanded(
              child: Text(
                isRegionalSuggestion
                    ? 'മലയാളത്തിലേക്ക് മാറ്റണോ?'
                    : 'Choose your voice & display language',
                style:
                    const TextStyle(fontWeight: FontWeight.w700, fontSize: 15),
              ),
            ),
            OutlinedButton.icon(
              onPressed: _speakLanguagePrompt,
              icon: const Icon(Icons.volume_up_outlined, size: 17),
              label: const Text('Listen'),
              style: OutlinedButton.styleFrom(
                foregroundColor: _deepGreen,
                side: const BorderSide(color: Color(0xFFD5E8D6)),
                visualDensity: VisualDensity.compact,
              ),
            ),
          ],
        ),
        if (isRegionalSuggestion) ...[
          const SizedBox(height: 8),
          Text(
            'You appear to be in ${location.state.isNotEmpty ? location.state : location.district}. Switch Agry-Key and voice replies to ${_languageName(suggestedLanguage)}?',
            style: const TextStyle(
                fontSize: 13, color: Colors.black54, height: 1.45),
          ),
        ],
        const SizedBox(height: 18),
        if (isRegionalSuggestion)
          FilledButton.icon(
            onPressed:
                _loadingGps ? null : () => _continueToMap(suggestedLanguage),
            icon: const Icon(Icons.check),
            label: Text('Yes, ${_languageName(suggestedLanguage)}'),
            style: FilledButton.styleFrom(
              backgroundColor: _green,
              foregroundColor: Colors.white,
              minimumSize: const Size.fromHeight(52),
              shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(12)),
            ),
          ),
        if (isRegionalSuggestion) const SizedBox(height: 9),
        FilledButton(
          onPressed: _loadingGps ? null : () => _continueToMap('en'),
          style: FilledButton.styleFrom(
            backgroundColor:
                isRegionalSuggestion ? const Color(0xFFF2F3F2) : _green,
            foregroundColor:
                isRegionalSuggestion ? Colors.black87 : Colors.white,
            minimumSize: const Size.fromHeight(50),
            shape:
                RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
          ),
          child: Text(isRegionalSuggestion
              ? 'Continue in English'
              : 'Continue in English'),
        ),
        TextButton(
          onPressed: () => setState(() => _showLanguages = !_showLanguages),
          child: Text(
              _showLanguages
                  ? 'Hide other languages'
                  : 'Choose another language',
              style: const TextStyle(color: _green)),
        ),
        if (_showLanguages)
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: supportedLanguages
                .map((language) => ActionChip(
                      label: Text(language.nativeName),
                      onPressed: _loadingGps
                          ? null
                          : () => _continueToMap(language.code),
                    ))
                .toList(),
          ),
        const Padding(
            padding: EdgeInsets.symmetric(vertical: 13),
            child: Divider(height: 1)),
        Row(
          children: [
            const Expanded(
                child: Text('Need a different farm location?',
                    style: TextStyle(fontSize: 12, color: Colors.black54))),
            TextButton(
              onPressed: () => setState(() => _showSearch = !_showSearch),
              child: const Text('Search another place',
                  style: TextStyle(color: _green)),
            ),
          ],
        ),
        if (_showSearch) ...[
          VoiceTextField(
            controller: _searchController,
            hintText: Localizations.localeOf(context).languageCode == 'ml'
                ? 'ഗ്രാമമോ പട്ടണമോ പറയൂ'
                : 'Village, town, or district',
            onVoiceSubmitted: (_) => _searchLocation(),
            onSubmitted: (_) => _searchLocation(),
          ),
          const SizedBox(height: 8),
          SizedBox(
            width: double.infinity,
            child: OutlinedButton.icon(
              onPressed: _searching ? null : _searchLocation,
              icon: _searching
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.search),
              label: const Text('Search place'),
            ),
          ),
          if (_placeResults.isNotEmpty) ...[
            const SizedBox(height: 8),
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 190),
              child: ListView.separated(
                shrinkWrap: true,
                itemCount: _placeResults.length,
                separatorBuilder: (_, __) => const Divider(height: 1),
                itemBuilder: (context, index) {
                  final place = _placeResults[index];
                  return ListTile(
                    dense: true,
                    leading: const Icon(Icons.place_outlined, color: _green),
                    title: Text(
                      (place['locality'] ??
                              place['formatted_address'] ??
                              'Place')
                          .toString(),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    subtitle: Text(
                      (place['formatted_address'] ?? '').toString(),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                    onTap: _searching
                        ? null
                        : () async {
                            setState(() {
                              _searching = true;
                              _placeResults = const [];
                            });
                            await _resolveCoordinates(
                              (place['latitude'] as num).toDouble(),
                              (place['longitude'] as num).toDouble(),
                              selectedPlace: place,
                            );
                            if (mounted) {
                              setState(() => _searching = false);
                            }
                          },
                  );
                },
              ),
            ),
          ],
        ],
        if (_error != null) ...[
          const SizedBox(height: 8),
          Text(_error!,
              style: const TextStyle(color: Colors.red, fontSize: 12)),
        ],
      ],
    );
  }

  Widget _buildSearchFallback() {
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Icon(Icons.location_searching, color: _green, size: 42),
        const SizedBox(height: 12),
        const Text('Location not detected',
            style: TextStyle(fontSize: 19, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        Text(_error ?? 'Allow GPS or search for your farm location.',
            style: const TextStyle(color: Colors.black54)),
        const SizedBox(height: 18),
        SizedBox(
          width: double.infinity,
          child: FilledButton.icon(
            onPressed: _detectGps,
            icon: const Icon(Icons.my_location),
            label: const Text('Retry GPS'),
            style: FilledButton.styleFrom(
                backgroundColor: _green, foregroundColor: Colors.white),
          ),
        ),
        const SizedBox(height: 12),
        VoiceTextField(
          controller: _searchController,
          hintText: Localizations.localeOf(context).languageCode == 'ml'
              ? 'ഗ്രാമമോ പട്ടണമോ പറയൂ'
              : 'Village, town, or district',
          onVoiceSubmitted: (_) => _searchLocation(),
          onSubmitted: (_) => _searchLocation(),
        ),
        const SizedBox(height: 8),
        SizedBox(
          width: double.infinity,
          child: OutlinedButton.icon(
            onPressed: _searching ? null : _searchLocation,
            icon: const Icon(Icons.search),
            label: Text(_searching ? 'Searching…' : 'Search place'),
          ),
        ),
      ],
    );
  }
}
