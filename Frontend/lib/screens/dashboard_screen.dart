import 'dart:async';
import 'package:connectivity_plus/connectivity_plus.dart';
import '../services/farm_store.dart';
import '../services/farm_location.dart';
import '../widgets/teach_ai.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../l10n/app_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../core/app_state.dart';
import '../core/locale_provider.dart';
import '../models/farm.dart';
import '../models/farm_models.dart';
import '../services/decision_service.dart';
import '../services/api_service.dart';
import '../services/weather_service.dart';
import '../models/weather.dart';
import 'location_setup_screen.dart';
import 'farm_map_measurement_screen.dart';
import 'all_services_screen.dart';
import 'market_screen.dart';
import 'crop_advisory_screen.dart';
import 'profit_intelligence_screen.dart';
import 'profile_screen.dart';
import 'weather_screen.dart';
import 'alerts_screen.dart';
import 'farmer_products_screen.dart';
import 'farmer_orders_screen.dart';
import '../services/update_service.dart';
import '../services/tts_service.dart';
import '../services/voice_navigation_service.dart';
import '../services/token_service.dart';
import '../widgets/front_page_income_card.dart';
import '../widgets/crop_video_backdrop.dart';
import '../widgets/weather_video_banner.dart';

class DashboardScreen extends ConsumerStatefulWidget {
  const DashboardScreen({super.key});

  @override
  ConsumerState<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends ConsumerState<DashboardScreen> {
  bool _market = false;
  String? _reading;
  final _prices = GlobalKey<MarketScreenState>();
  WeatherData? _weatherData;
  Future<void> _read(String message) async {
    if (_reading != null) {
      await TTSService.stop();
      if (mounted) setState(() => _reading = null);
      return;
    }
    if (TTSService.isMuted) TTSService.setMuted(false);
    setState(() => _reading = message);
    await TTSService.speak(message);
    if (mounted && _reading == message) setState(() => _reading = null);
  }

  bool _isWeatherLoading = false;
  FarmKnowledgeBase? _homeKnowledgeBase;
  MeasuredPlot? _homeMeasuredPlot;
  int? _homePlotId;
  int? _selectedPlotId;
  List<Plot> _availablePlots = const [];
  Plot? _activePlot;
  bool _plotNeedsCropStatusChoice = false;
  bool _updatingPlotCropStatus = false;
  CropIncomePrediction? _activeHomeCrop;
  Map<String, dynamic> _homeDataStatus = const {};
  bool _isHomeCropLoading = false;
  String? _homeCropMessage;
  bool _homeIsSowed = false;
  String? _homePrefsKey;
  FarmStore? _store;
  StreamSubscription<List<ConnectivityResult>>? _network;
  String? _savedAt;
  bool _weatherCached = false;
  LocationState? _weatherFarm;
  String? get _weatherLocation {
    final place = _weatherFarm;
    if (place == null) return null;
    final label =
        [place.district, place.state].where((s) => s.isNotEmpty).join(', ');
    return label.isEmpty
        ? '${place.latitude.toStringAsFixed(3)}, ${place.longitude.toStringAsFixed(3)}'
        : label;
  }

  Timer? _weatherRefresh;
  int _weatherRequest = 0;
  bool _refreshing = false;
  CropVideoScene? _manualCrop;

  Future<void> _restore() async {
    _store = await FarmStore.open();
    if (!mounted || _store == null) return;
    unawaited(_store!.flush());
    try {
      _network = Connectivity().onConnectivityChanged.listen((connections) {
        if (connections.any((c) => c != ConnectivityResult.none)) {
          unawaited(_store!.flush());
          if (_savedAt != null && mounted && !_refreshing) {
            _loadHomeCropEstimate();
          }
        }
      }, onError: (_) {});
      final snap = _store!.read('home');
      if (snap == null) return;
      final district = snap['district'] as String;
      final area = (snap['acres'] as num).toDouble();
      final loc = DetectedLocation(
          locality: district,
          district: district,
          state: snap['state'],
          formattedAddress: district);
      final plot = MeasuredPlot(
          location: loc, areaAcres: area, lat: snap['lat'], lng: snap['lng']);
      final result = snap['result'] as Map<String, dynamic>;
      final saved = DateTime.parse(snap['time']);
      final kb = DateTime.now().difference(saved).inHours < 24
          ? _knowledgeBaseFromAutoRecommendation(result,
              areaAcres: area, location: loc, district: district)
          : null;
      final profileId = snap['profileId'] ?? AppState.farmerProfileId;
      final key = profileId == null
          ? null
          : 'agrykey_home_sowed_${profileId}_${snap["id"]}';
      final selectedId =
          key == null ? null : _store!.prefs.getString('${key}_crop_id');
      final selected = key != null && _store!.prefs.getBool(key) == true
          ? kb?.allCrops.where((c) => c.cropId == selectedId).firstOrNull
          : null;
      final weather = _store!.read('weather_${snap["id"]}');
      setState(() {
        _homePlotId = snap['id'];
        _homeMeasuredPlot = plot;
        _homeDataStatus = result['data_collection_status'] ?? {};
        _homeKnowledgeBase = kb;
        _homePrefsKey = key;
        _homeIsSowed = key != null &&
            selected != null &&
            (_store!.prefs.getBool(key) ?? false);
        _activeHomeCrop = selected ?? kb?.recommendedCrop;
        _savedAt = saved.toLocal().toString().substring(0, 16);
        AppState.activeFarm = LocationState(
            district: district,
            state: loc.state,
            latitude: plot.lat ?? 0,
            longitude: plot.lng ?? 0);
        if (weather != null &&
            weather['farmLat'] == plot.lat &&
            weather['farmLng'] == plot.lng) {
          _weatherData = WeatherData.fromJson(weather);
          _weatherFarm = AppState.activeFarm;
          _weatherCached = true;
        }
      });
    } catch (e) {
      debugPrint('Could not restore saved farm snapshot');
    }
  }

  Future<void> _teach(bool ml) async {
    final id = _homePlotId;
    if (id == null) return;
    final message = await showModalBottomSheet<String>(
        context: context,
        isScrollControlled: true,
        builder: (_) => TeachAI(
            plotId: id,
            ml: ml,
            planted: _homeIsSowed ? _activeHomeCrop?.cropId : null));
    if (mounted && message != null) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }

  @override
  void initState() {
    super.initState();
    VoiceNavigationService.errorNotifier.addListener(_showVoiceError);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _checkLocationAndLoad();
      if (mounted) {
        UpdateService.checkForUpdate(context);
      }
    });
  }

  void _showVoiceError() {
    if (!mounted ||
        ModalRoute.of(context)?.isCurrent != true ||
        VoiceNavigationService.errorNotifier.value == null) {
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(context.l10n.isMalayalam
            ? 'ശബ്ദം തിരിച്ചറിയാൻ കഴിഞ്ഞില്ല. മൈക്ക് അനുമതി പരിശോധിച്ച് വീണ്ടും ശ്രമിക്കുക.'
            : 'Speech recognition failed. Check microphone permission and try again.')));
  }

  @override
  void dispose() {
    _weatherRefresh?.cancel();
    _network?.cancel();
    VoiceNavigationService.errorNotifier.removeListener(_showVoiceError);
    if (_reading != null) TTSService.stop();
    super.dispose();
  }

  Future<void> _checkLocationAndLoad() async {
    await _restore();
    if (!mounted) return;
    final session = await TokenService.loadSession();
    if (!mounted) return;
    if (session.farmPayload['farmer_profile_id'] != null) {
      try {
        final profile = await resolveFarmProfile(session.farmPayload);
        if (!mounted) return;
        AppState.useFarm(profile);
        if (_homeMeasuredPlot != null &&
            (_homePlotId != profile.primaryPlot?.id ||
                _homeMeasuredPlot!.location.district !=
                    AppState.activeFarm.district ||
                _homeMeasuredPlot!.lat != AppState.activeFarm.latitude ||
                _homeMeasuredPlot!.lng != AppState.activeFarm.longitude)) {
          _homeKnowledgeBase = null;
          _homeMeasuredPlot = null;
          _homePlotId = null;
          _homeDataStatus = {};
          _activeHomeCrop = null;
          _savedAt = null;
        }
      } catch (_) {
        debugPrint('Saved farm location could not be restored');
      }
    }
    final savedCrop =
        session.mainCrop.isEmpty ? session.userCrop : session.mainCrop;
    _manualCrop ??= resolveCropVideoScene(null, savedCrop);

    unawaited(_fetchLiveWeather());
    _loadHomeCropEstimate();
  }

  Future<void> _loadHomeCropEstimate() async {
    if (!mounted || _refreshing) return;
    final ml = context.l10n.isMalayalam;
    _refreshing = true;
    setState(() {
      _isHomeCropLoading = _homeKnowledgeBase == null;
      _homeCropMessage = null;
    });

    try {
      final profile =
          await ref.read(savedFarmProfileProvider.notifier).refresh();
      if (!mounted) return;
      if (profile == null && _savedAt != null) return;
      if (profile == null) {
        if (!_isWeatherLoading && _weatherData == null) _fetchLiveWeather();
        if (!mounted) return;
        setState(() {
          _homeKnowledgeBase = null;
          _homeMeasuredPlot = null;
          _homeCropMessage = ml
              ? 'വരുമാനം കണക്കാക്കാൻ സ്ഥലം അടയാളപ്പെടുത്തുക.'
              : 'Map a plot to estimate income.';
          _isHomeCropLoading = false;
        });
        return;
      }

      final selectedPlot = _resolveSelectedPlot(profile);
      final plot = selectedPlot;
      final areaAcres =
          plot?.areaSqM != null && plot!.areaSqM! > 0 && plot.farmerConfirmed
              ? plot.areaSqM! / 4046.8564224
              : plot?.acreage ?? profile.totalAcreage;
      final plotChanged = _homePlotId != plot?.id;
      if (plotChanged ||
          (_homeMeasuredPlot != null &&
              (_homeMeasuredPlot!.lat != AppState.activeFarm.latitude ||
                  _homeMeasuredPlot!.lng != AppState.activeFarm.longitude ||
                  _homeMeasuredPlot!.location.district !=
                      AppState.activeFarm.district))) {
        _weatherData = null;
        _weatherFarm = null;
        _weatherCached = false;
        _homeKnowledgeBase = null;
        _homeDataStatus = {};
        _activeHomeCrop = null;
        _homePlotId = null;
        _savedAt = null;
        if (mounted) {
          setState(() => _isHomeCropLoading = true);
        }
        await _store?.prefs.remove(_store!.key('home'));
      }
      if (!mounted) return;
      _fetchLiveWeather();
      if (areaAcres == null || areaAcres <= 0) {
        if (!mounted) return;
        setState(() {
          _availablePlots = profile.plots;
          _activePlot = plot;
          _selectedPlotId = plot?.id;
          _homeKnowledgeBase = null;
          _homeMeasuredPlot = null;
          _plotNeedsCropStatusChoice = false;
          _homeCropMessage = ml
              ? 'സ്ഥലത്തിന്റെ അതിർത്തി സ്ഥിരീകരിക്കുക.'
              : 'Confirm your plot boundary to estimate income.';
          _isHomeCropLoading = false;
        });
        return;
      }

      final farm = AppState.activeFarm;
      final district = farm.district;
      final state = farm.state;
      final latitude = plot?.latitude ?? (farm.latitude == 0 ? null : farm.latitude);
      final longitude = plot?.longitude ?? (farm.longitude == 0 ? null : farm.longitude);
      if (district.isEmpty && latitude == null) return;
      final location = DetectedLocation(
        locality: profile.village ?? district,
        district: district,
        state: state,
        formattedAddress: [profile.village, district, state]
            .whereType<String>()
            .where((part) => part.trim().isNotEmpty)
            .join(', '),
      );
      final measuredPlot = MeasuredPlot(
        areaAcres: areaAcres,
        lat: latitude,
        lng: longitude,
        location: location,
      );

      if (!mounted) return;
      setState(() {
        _availablePlots = profile.plots;
        _activePlot = plot;
        _selectedPlotId = plot?.id;
        _homeMeasuredPlot = measuredPlot;
        _homePlotId = plot?.farmerConfirmed == true ? plot?.id : null;
      });
      final pid = _homePlotId;
      if (pid != null) unawaited(_cacheCatalog(pid));
      Map<String, dynamic> result;
      try {
        result = await ref.read(decisionServiceProvider).autoRecommendCrops(
              plotId: _homePlotId,
              latitude: latitude,
              longitude: longitude,
              village: _homePlotId == null ? profile.village : null,
              subDistrict: _homePlotId == null ? profile.subDistrict : null,
              district: district.isNotEmpty ? district : null,
              state: state.isNotEmpty ? state : null,
              locationSource: plot?.measurementSource ?? 'SAVED_FARM_PROFILE',
              originalCrop: plot?.cropSowed == true ? plot?.currentCrop : null,
              farmArea: areaAcres,
              areaUnit: 'acres',
            );
      } catch (e) {
        debugPrint('Crop service unavailable: $e');
        if (_savedAt != null) return;
        result = {};
      }
      final dataStatus = result['data_collection_status'] is Map
          ? Map<String, dynamic>.from(result['data_collection_status'] as Map)
          : <String, dynamic>{};
      final knowledgeBase = _knowledgeBaseFromAutoRecommendation(
        result,
        areaAcres: areaAcres,
        location: location,
        district: district,
      );

      if (pid != null && result.isNotEmpty) {
        await _store?.save('home', {
          'id': pid,
          'profileId': profile.farmerProfileId,
          'acres': areaAcres,
          'lat': latitude,
          'lng': longitude,
          'district': district,
          'state': state,
          'time': DateTime.now().toUtc().toIso8601String(),
          'result': {
            'data_collection_status': dataStatus,
            'recommended_alternatives': result['recommended_alternatives']
          }
        });
      }
      final profileKey =
          'agrykey_home_sowed_${profile.farmerProfileId}_${plot?.id}';
      final prefs = await SharedPreferences.getInstance();
      final bool? backendSowed = plot?.cropSowed;
      final bool hasLocalSowed = prefs.containsKey(profileKey);
      final sowed = backendSowed ?? (prefs.getBool(profileKey) ?? false);
      final savedCropId = prefs.getString('${profileKey}_crop_id');
      final inferredSowingId =
          plot?.currentCrop ?? plot?.cropsCurrentlyGrown.firstOrNull;
      final reportedSowingId =
          (sowed ? (inferredSowingId ?? savedCropId) : null);
      CropIncomePrediction? selectedCrop;
      for (final item
          in knowledgeBase?.allCrops ?? const <CropIncomePrediction>[]) {
        if ((sowed && savedCropId != null && item.cropId == savedCropId) ||
            (reportedSowingId != null &&
                (item.cropId.toLowerCase() == reportedSowingId.toLowerCase() ||
                    item.cropNameEn.toLowerCase() ==
                        reportedSowingId.toLowerCase()))) {
          selectedCrop = item;
          break;
        }
      }
      if (selectedCrop == null && sowed && reportedSowingId != null) {
        selectedCrop = CropIncomePrediction(
          cropId: reportedSowingId,
          cropNameEn: reportedSowingId,
          cropNameLocal: reportedSowingId,
          seasonSuitability: '',
          durationDays: null,
          waterNeed: null,
          suitabilityScore: null,
          marketPriceInrPerKg: null,
          grossRevenueInr: 0,
          fuelAndMachineryInr: null,
          totalInputCostInr: 0,
          expectedNetIncomeInr: 0,
          rationaleLocal: ml
              ? 'ഈ പ്ലോട്ടിൽ വിതച്ച വിളയായി രേഖപ്പെടുത്തിയിരിക്കുന്നു.'
              : 'Recorded as currently sowed on this plot.',
          districtAcreSharePct: null,
          hasFinancialEstimate: false,
        );
      }
      if (!mounted) return;
      setState(() {
        _savedAt = null;
        _homePrefsKey = profileKey;
        _plotNeedsCropStatusChoice = plot != null &&
            plot.farmerConfirmed &&
            backendSowed == null &&
            !hasLocalSowed;
        _homeIsSowed = sowed && (selectedCrop != null || reportedSowingId != null);
        _homeKnowledgeBase = knowledgeBase;
        _homeMeasuredPlot = measuredPlot;
        _activeHomeCrop = selectedCrop ?? knowledgeBase?.recommendedCrop;
        _homeDataStatus = dataStatus;
        _homeCropMessage = knowledgeBase == null
            ? (ml
                ? 'വരുമാനം കണക്കാക്കാൻ വിവരങ്ങൾ പോരാ.'
                : 'More data is needed to estimate income.')
            : null;
        _isHomeCropLoading = false;
      });
    } catch (e) {
      if (!mounted || _savedAt != null) return;
      if (!_isWeatherLoading && _weatherData == null) _fetchLiveWeather();
      setState(() {
        _homeKnowledgeBase = null;
        _homeMeasuredPlot = null;
        _homeCropMessage = ml
            ? 'കൃഷിയിടത്തിന്റെ വിവരങ്ങൾ ലഭിച്ചില്ല.'
            : 'Farm details could not be loaded.';
        _isHomeCropLoading = false;
      });
      debugPrint('[Dashboard] Farm estimate load failed: $e');
    } finally {
      _refreshing = false;
      if (mounted && _isHomeCropLoading) {
        setState(() => _isHomeCropLoading = false);
      }
    }
  }

  Plot? _resolveSelectedPlot(SavedFarmProfile profile) {
    if (_selectedPlotId != null) {
      for (final p in profile.plots) {
        if (p.id == _selectedPlotId) return p;
      }
    }
    return profile.primaryPlot ?? profile.plots.firstOrNull;
  }

  Future<void> _selectDashboardPlot(Plot plot) async {
    if (_selectedPlotId == plot.id) return;
    setState(() {
      _selectedPlotId = plot.id;
      _homeKnowledgeBase = null;
      _activeHomeCrop = null;
      _plotNeedsCropStatusChoice = false;
    });
    await _loadHomeCropEstimate();
  }

  Future<String?> _pickSowedCropDialog(bool ml) async {
    final kbCrops = _homeKnowledgeBase?.allCrops ?? const <CropIncomePrediction>[];
    final suggestions = <String>[
      for (final c in kbCrops) c.cropNameEn,
      'Paddy',
      'Coconut',
      'Banana',
      'Vegetables',
      'Tapioca',
      'Ginger',
      'Groundnut',
    ];
    final unique = <String>{};
    final options = [
      for (final s in suggestions)
        if (unique.add(s.toLowerCase())) s
    ];
    String chosen = _activeHomeCrop?.cropNameEn ?? options.first;
    final customController = TextEditingController();
    final result = await showDialog<String>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: Text(ml ? 'ഏത് വിളയാണ് വിതച്ചത്?' : 'Which crop did you grow?'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  ml
                      ? 'ഈ പ്ലോട്ടിൽ ഇപ്പോൾ കൃഷി ചെയ്യുന്ന വിള തിരഞ്ഞെടുക്കുക.'
                      : 'Select the crop already growing on this plot:',
                  style: const TextStyle(fontSize: 13),
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: options.map((opt) {
                    final selected =
                        opt.toLowerCase() == chosen.toLowerCase() &&
                            customController.text.trim().isEmpty;
                    return ChoiceChip(
                      label: Text(opt),
                      selected: selected,
                      onSelected: (_) => setDialogState(() {
                        chosen = opt;
                        customController.clear();
                      }),
                    );
                  }).toList(),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: customController,
                  decoration: InputDecoration(
                    labelText: ml
                        ? 'അല്ലെങ്കിൽ മറ്റൊരു വിള നൽകുക'
                        : 'Or enter another crop',
                    border: const OutlineInputBorder(),
                    isDense: true,
                  ),
                  onChanged: (_) => setDialogState(() {}),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, null),
              child: Text(ml ? 'റദ്ദാക്കുക' : 'Cancel'),
            ),
            FilledButton(
              onPressed: () {
                final custom = customController.text.trim();
                Navigator.pop(dialogContext, custom.isNotEmpty ? custom : chosen);
              },
              child: Text(ml ? 'സ്ഥിരീകരിക്കുക' : 'Confirm'),
            ),
          ],
        ),
      ),
    );
    customController.dispose();
    return result;
  }

  Future<void> _answerPlotCropStatus(Plot plot, {required bool sowed}) async {
    if (_updatingPlotCropStatus) return;
    final ml = context.l10n.isMalayalam;
    String? chosenCrop;
    if (sowed) {
      chosenCrop = await _pickSowedCropDialog(ml);
      if (chosenCrop == null || chosenCrop.trim().isEmpty || !mounted) return;
    }

    setState(() => _updatingPlotCropStatus = true);
    Plot? updatedPlot;
    try {
      if (plot.id != null) {
        updatedPlot = await ref.read(decisionServiceProvider).updatePlotCropStatus(
              plot.id!,
              cropSowed: sowed,
              currentCrop: chosenCrop,
            );
      }
    } catch (e) {
      debugPrint('Could not persist plot crop status to backend: $e');
    }

    final key = _homePrefsKey;
    if (key != null) {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setBool(key, sowed);
      if (sowed && chosenCrop != null) {
        await prefs.setString('${key}_crop_id', chosenCrop);
      } else {
        await prefs.remove('${key}_crop_id');
      }
    }

    if (!mounted) return;
    setState(() {
      _updatingPlotCropStatus = false;
      _plotNeedsCropStatusChoice = false;
      _homeIsSowed = sowed;
      if (updatedPlot != null) {
        _activePlot = updatedPlot;
      }
    });
    await _loadHomeCropEstimate();
  }

  Future<void> _cacheCatalog(int id) async {
    try {
      final catalog = await ApiService.requestJson(
          method: 'GET', endpoint: '/api/v1/learning/status/$id');
      await _store?.save('catalog_$id', catalog);
    } catch (_) {}
  }

  FarmKnowledgeBase? _knowledgeBaseFromAutoRecommendation(
    Map<String, dynamic> result, {
    required double areaAcres,
    required DetectedLocation location,
    required String district,
  }) {
    final rawAlternatives = result['recommended_alternatives'];

    final crops = <CropIncomePrediction>[];
    for (final raw in (rawAlternatives is List ? rawAlternatives : const [])
        .whereType<Map>()) {
      final item = Map<String, dynamic>.from(raw);
      final net = (item['expected_net_profit_inr'] as num?)?.round();
      final cost = (item['total_cultivation_cost_inr'] as num?)?.round();
      final hasMoney = net != null && cost != null && cost > 0;
      final pricePerTonne =
          (item['expected_price_inr_per_tonne'] as num?)?.toDouble();
      final cropName = (item['crop_name'] ?? '').toString();
      if (cropName.trim().isEmpty) continue;

      final priceObsDate = item['price_observation_date']?.toString();
      final priceSrcType = item['price_source_type']?.toString();
      final missingEv = (item['missing_evidence'] as List? ?? const [])
          .map((e) => e.toString())
          .toList(growable: false);

      crops.add(CropIncomePrediction(
        cropId: (item['crop_id'] ?? cropName).toString(),
        cropNameEn: cropName,
        cropNameLocal: cropName,
        seasonSuitability: (item['suitability_status'] ?? '').toString(),
        durationDays: (item['crop_duration_days'] as num?)?.toInt(),
        waterNeed: null,
        suitabilityScore: null,
        marketPriceInrPerKg:
            pricePerTonne != null ? pricePerTonne / 1000 : null,
        grossRevenueInr: hasMoney ? net + cost : 0,
        fuelAndMachineryInr: null,
        totalInputCostInr: cost ?? 0,
        expectedNetIncomeInr: net ?? 0,
        rationaleLocal: [
          if (item['conservative_return_inr'] is num)
            'Downside scenario ₹${item["conservative_return_inr"]}',
          if (item['main_risks'] is List)
            ...(item['main_risks'] as List).take(2),
          if (item['forecast_model'] != null)
            'Price model ${item["forecast_model"]}'
          else if (priceSrcType == 'CACHED_MANDI' && priceObsDate != null)
            'Mandi price $priceObsDate'
          else if (!hasMoney && item['explanation'] != null)
            item['explanation'].toString(),
        ].join(' · '),
        districtAcreSharePct: null,
        hasFinancialEstimate: hasMoney,
        recommendationTier: item['recommendation_tier']?.toString(),
        priceSourceType: priceSrcType,
        priceObservationDate: priceObsDate,
        costCoverageStatus: item['cost_coverage_status']?.toString(),
        missingEvidence: missingEv,
      ));
    }
    if (crops.isEmpty) return null;
    crops.sort((a, b) {
      if (a.hasFinancialEstimate != b.hasFinancialEstimate) {
        return a.hasFinancialEstimate ? -1 : 1;
      }
      return b.expectedNetIncomeInr.compareTo(a.expectedNetIncomeInr);
    });

    final status = result['data_collection_status'] is Map
        ? Map<String, dynamic>.from(result['data_collection_status'] as Map)
        : <String, dynamic>{};
    final rawFuel = status['fuel'] is Map
        ? Map<String, dynamic>.from(status['fuel'] as Map)
        : <String, dynamic>{};
    final fuelAvailable = rawFuel['status'] == 'AVAILABLE';
    return FarmKnowledgeBase(
      locationLabel: [location.district, location.state]
          .where((part) => part.trim().isNotEmpty)
          .join(', '),
      plotAreaAcres: areaAcres,
      spokenOverviewLocal:
          'Estimated crop returns for ${areaAcres.toStringAsFixed(2)} acres in $district.',
      fuelRates: LiveFuelRates(
        petrolInrPerLitre:
            (rawFuel['petrol_rate_per_liter'] as num?)?.toDouble(),
        dieselInrPerLitre:
            (rawFuel['diesel_rate_per_liter'] as num?)?.toDouble(),
        cityOrDistrict: district,
        observedDate: rawFuel['effective_date']?.toString(),
        sourceLabel: fuelAvailable ? 'Backend fuel dataset' : 'Unavailable',
        note:
            fuelAvailable ? null : 'No fuel rate is included in this estimate.',
      ),
      fertilizerRates: const <LiveFertilizerRate>[],
      mandiPrices: const <LiveMandiPriceItem>[],
      recommendedCrop: crops.first,
      alternativeCrops: crops.skip(1).toList(growable: false),
    );
  }

  Future<void> _setHomeSowed(bool value) async {
    final key = _homePrefsKey;
    if (key == null) return;
    String? chosenCrop;
    if (value) {
      final ml = context.l10n.isMalayalam;
      chosenCrop = await _pickSowedCropDialog(ml);
      if (chosenCrop == null || chosenCrop.trim().isEmpty || !mounted) return;
    }

    final plotId = _activePlot?.id;
    if (plotId != null) {
      try {
        final updated =
            await ref.read(decisionServiceProvider).updatePlotCropStatus(
                  plotId,
                  cropSowed: value,
                  currentCrop: chosenCrop,
                );
        if (mounted) _activePlot = updated;
      } catch (e) {
        debugPrint('Could not sync plot crop status to backend: $e');
      }
    }

    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool(key, value);
    if (value && chosenCrop != null) {
      await prefs.setString('${key}_crop_id', chosenCrop);
    } else {
      await prefs.remove('${key}_crop_id');
    }

    if (!mounted) return;
    setState(() {
      _plotNeedsCropStatusChoice = false;
      _homeIsSowed = value;
      if (value && chosenCrop != null) {
        final match = _homeKnowledgeBase?.allCrops
            .where((c) =>
                c.cropId.toLowerCase() == chosenCrop!.toLowerCase() ||
                c.cropNameEn.toLowerCase() == chosenCrop.toLowerCase())
            .firstOrNull;
        if (match != null) {
          _activeHomeCrop = match;
        }
      }
    });
  }

  Future<void> _selectHomeCrop(CropIncomePrediction crop) async {
    setState(() => _activeHomeCrop = crop);
    final key = _homePrefsKey;
    if (key == null) return;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('${key}_crop_id', crop.cropId);
  }

  void _speakDashboardGreeting(WeatherData weather) {
    if (!mounted) return;
    final l10n = context.l10n;
    final loc = _weatherLocation ??
        "${AppState.activeFarm.district}, ${AppState.activeFarm.state}";
    final temp = "${weather.temperature.toStringAsFixed(1)}°C";
    _read([
      l10n.dashboardVoiceGreeting(loc, temp),
      weatherCondition(weather.condition, l10n.isMalayalam),
      if (_weatherAlertMessage() != null) _weatherAlertMessage()!,
      if (_activeHomeCrop != null) _activeHomeCrop!.cropNameLocal
    ].join('. '));
  }

  void _toggleVoice() {
    if (_reading != null) {
      _read('');
      return;
    }
    final voice = VoiceNavigationService.currentState;
    if (voice == VoiceInteractionState.listening) {
      VoiceNavigationService.stopListening();
      return;
    }
    if (voice == VoiceInteractionState.speaking) {
      VoiceNavigationService.stopSpeaking();
      return;
    }
    VoiceNavigationService.startListening(
        context: context,
        ref: ref,
        currentScreenName: _market ? 'market' : 'dashboard');
  }

  Future<void> _fetchLiveWeather() async {
    if (!mounted) return;
    final place = AppState.activeFarm;
    final request = ++_weatherRequest;
    _weatherRefresh?.cancel();
    final previous = _weatherFarm;
    final valid =
        SavedFarmProfile.validCoordinates(place.latitude, place.longitude);
    setState(() {
      if (!valid ||
          previous?.latitude != place.latitude ||
          previous?.longitude != place.longitude) {
        _weatherData = null;
        _weatherCached = false;
      }
      _weatherFarm = valid ? place : null;
      _isWeatherLoading = valid && _weatherData == null;
    });
    if (!valid) return;
    _weatherRefresh = Timer.periodic(const Duration(minutes: 15), (_) {
      if (mounted &&
          ModalRoute.of(context)?.isCurrent == true &&
          WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed) {
        _fetchLiveWeather();
      }
    });
    WeatherData? data;
    try {
      data = await WeatherService.fetchWeather(
          lat: place.latitude, lng: place.longitude);
    } catch (e) {
      debugPrint('Farm weather unavailable: $e');
    }
    if (!mounted || request != _weatherRequest) return;
    setState(() {
      _weatherCached = data == null && _weatherData != null;
      _weatherData = data ?? _weatherData;
      _isWeatherLoading = false;
    });
    if (data != null && _homePlotId != null) {
      await _store?.save('weather_$_homePlotId', {
        ...data.toJson(),
        'farmLat': place.latitude,
        'farmLng': place.longitude,
      });
    }
  }

  String? _weatherAlertMessage() {
    final weather = _weatherData;
    if (weather == null) return null;
    for (final day in weather.forecast) {
      if (day.maxTemp >= 36) {
        final temp = day.maxTemp.toStringAsFixed(0);
        return ref.read(localeProvider).languageCode == 'ml'
            ? 'ചൂട് കൂടാൻ സാധ്യതയുണ്ട് ($temp°C). ജലസേചനം ശ്രദ്ധിക്കുക; ഉച്ചസമയത്തെ കൃഷിപ്പണി ഒഴിവാക്കുക.'
            : 'High temperature expected ($temp°C). Check irrigation and avoid field work during peak heat.';
      }
    }
    final advisory = weather.agriculturalAdvisory?.trim();
    if (advisory != null &&
        RegExp(r'warning|alert|heat|heavy rain|flood|drought',
                caseSensitive: false)
            .hasMatch(advisory)) {
      return advisory;
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final l10n = context.l10n;
    final languageCode = ref.watch(localeProvider).languageCode;
    final ml = languageCode == 'ml';
    final compactHeader = MediaQuery.sizeOf(context).width < 380 ||
        MediaQuery.textScalerOf(context).scale(14) > 18;
    final area = _homeMeasuredPlot?.areaAcres.toStringAsFixed(2);
    final scene = resolveWeatherScene(_weatherData);
    final location = [AppState.activeFarm.district, AppState.activeFarm.state]
        .where((v) => v.isNotEmpty)
        .join(', ');

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        elevation: 0,
        toolbarHeight: 56,
        systemOverlayStyle: SystemUiOverlayStyle.light,
        flexibleSpace: IgnorePointer(
            child: WeatherVideoBanner(
                scene: scene,
                period: weatherPeriod(_weatherData),
                header: true,
                child: const SizedBox.expand())),
        backgroundColor: const Color(0xFF12251D),
        titleSpacing: 12,
        title: Row(
          children: [
            Container(
              width: 34,
              height: 34,
              decoration: BoxDecoration(
                color: const Color(0xFF1D3328),
                border: Border.all(color: Colors.white70),
                borderRadius: BorderRadius.circular(8),
              ),
              child: ClipRRect(
                  borderRadius: BorderRadius.circular(7),
                  child:
                      Image.asset('assets/images/logo.png', fit: BoxFit.cover)),
            ),
            const SizedBox(width: 8),
            Flexible(
                child: Text(_market ? (ml ? 'വിലകൾ' : 'Prices') : 'AGRI KEY',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                        fontWeight: FontWeight.w800,
                        fontSize: 17,
                        color: Colors.white))),
          ],
        ),
        actions: [
          ValueListenableBuilder<bool>(
            valueListenable: TTSService.muteNotifier,
            builder: (ctx, isMuted, _) {
              return IconButton(
                tooltip:
                    isMuted ? "Unmute Voice Companion" : "Mute Voice Companion",
                icon: Icon(isMuted ? Icons.volume_off : Icons.volume_up,
                    color: const Color(0xFF173320)),
                style: IconButton.styleFrom(
                  backgroundColor: const Color(0xFFFFC107),
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(10)),
                ),
                onPressed: () {
                  setState(() {
                    _reading = null;
                    TTSService.toggleMute();
                  });
                },
              );
            },
          ),
          if (compactHeader)
            IconButton(
              tooltip: languageCode == 'ml' ? 'Switch to English' : 'മലയാളം',
              onPressed: () => ref.read(localeProvider.notifier).setLocale(
                    Locale(languageCode == 'ml' ? 'en' : 'ml'),
                  ),
              icon: const Icon(Icons.language, size: 20),
              color: Colors.white,
            )
          else
            Padding(
              padding: const EdgeInsets.only(right: 10),
              child: OutlinedButton.icon(
                onPressed: () => ref.read(localeProvider.notifier).setLocale(
                      Locale(languageCode == 'ml' ? 'en' : 'ml'),
                    ),
                icon: const Icon(Icons.language, size: 16),
                label: Text(languageCode == 'ml' ? 'English' : 'മലയാളം'),
                style: OutlinedButton.styleFrom(
                  foregroundColor: Colors.white,
                  side: const BorderSide(color: Colors.white38),
                  padding: const EdgeInsets.symmetric(horizontal: 9),
                  visualDensity: VisualDensity.compact,
                ),
              ),
            ),
        ],
      ),
      bottomSheet: _reading == null
          ? null
          : Material(
              elevation: 12,
              color: Colors.white,
              borderRadius: BorderRadius.circular(24),
              child: ListTile(
                  title: Text(ml ? 'വായിക്കുന്നു…' : 'Reading…'),
                  subtitle: Text(_reading!,
                      maxLines: 4, overflow: TextOverflow.ellipsis),
                  trailing: IconButton(
                      icon: const Icon(Icons.close),
                      onPressed: () => _read('')))),
      body: _market
          ? MarketScreen(
              key: _prices,
              embedded: true,
              fuel: _homeDataStatus['fuel'],
              plotId: _homePlotId,
              area: _homeMeasuredPlot?.areaAcres)
          : RefreshIndicator(
              onRefresh: _loadHomeCropEstimate,
              child: SingleChildScrollView(
                key: const PageStorageKey('farm-home'),
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.fromLTRB(14, 12, 14, 22),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const SizedBox(height: 2),

                    if (_savedAt != null || _weatherCached)
                      Text(
                          '${ml ? "സൂക്ഷിച്ച വിവരം" : "Saved data"} · ${_savedAt ?? _weatherData?.updatedAt ?? ""}',
                          style: const TextStyle(color: Colors.brown)),

                    /// Weather Video Banner
                    if (location.isEmpty &&
                        _weatherFarm == null &&
                        !_isHomeCropLoading &&
                        _weatherData == null &&
                        !_isWeatherLoading)
                      Card(
                        elevation: 3,
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(24),
                        ),
                        child: InkWell(
                          borderRadius: BorderRadius.circular(24),
                          onTap: () {
                            Navigator.push(
                              context,
                              MaterialPageRoute(
                                builder: (_) => const LocationSetupScreen(),
                              ),
                            ).then((_) {
                              if (AppState.district.isNotEmpty) {
                                _loadHomeCropEstimate();
                              }
                            });
                          },
                          child: Container(
                            padding: const EdgeInsets.all(20),
                            decoration: BoxDecoration(
                              borderRadius: BorderRadius.circular(24),
                              color: const Color(0xFF1B5E20),
                            ),
                            child: Center(
                              child: Column(
                                children: [
                                  const Icon(Icons.location_off_outlined,
                                      color: Colors.amber, size: 48),
                                  const SizedBox(height: 12),
                                  Text(
                                    ml
                                        ? 'കാലാവസ്ഥ അറിയാൻ കൃഷിയിടം സ്ഥിരീകരിക്കുക'
                                        : 'Confirm your farm location for weather',
                                    style: const TextStyle(
                                        color: Colors.white,
                                        fontSize: 16,
                                        fontWeight: FontWeight.bold),
                                    textAlign: TextAlign.center,
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      )
                    else if (_isWeatherLoading ||
                        (_isHomeCropLoading && _weatherData == null))
                      TextButton.icon(
                        icon: const Icon(Icons.cloud_outlined),
                        label: Text(
                            _weatherLocation ?? l10n.dashboardActionWeather),
                        onPressed: () => Navigator.push(
                            context,
                            MaterialPageRoute(
                                builder: (_) => WeatherScreen(
                                    initial: _weatherData,
                                    location: _weatherLocation ?? location))),
                      )
                    else if (_weatherData != null)
                      WeatherVideoBanner(
                          scene: scene,
                          period: weatherPeriod(_weatherData),
                          onTap: () {
                            Navigator.push(
                              context,
                              MaterialPageRoute(
                                builder: (_) => WeatherScreen(
                                    initial: _weatherData,
                                    location: _weatherLocation ?? location),
                              ),
                            );
                          },
                          child: ConstrainedBox(
                              constraints: const BoxConstraints(minHeight: 106),
                              child: Row(children: [
                                Expanded(
                                    child: Column(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        mainAxisSize: MainAxisSize.min,
                                        children: [
                                      Text(
                                          '${ml ? "കൃഷിയിടം" : "Farm"} · ${_weatherLocation ?? location}',
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: const TextStyle(
                                              color: Colors.white70,
                                              fontSize: 12,
                                              fontWeight: FontWeight.bold)),
                                      Text(
                                          '${_weatherData!.temperature.round()}°C',
                                          style: const TextStyle(
                                              color: Colors.white,
                                              fontSize: 32,
                                              fontWeight: FontWeight.w900)),
                                      Text(
                                          weatherCondition(
                                              _weatherData!.condition, ml),
                                          style: const TextStyle(
                                              color: Colors.white,
                                              fontSize: 14,
                                              fontWeight: FontWeight.bold)),
                                      Text(
                                          [
                                            if (area != null)
                                              '$area ${ml ? "ഏക്കർ" : "acres"}',
                                            '${_weatherData!.humidity}% ${ml ? "ഈർപ്പം" : "humidity"}'
                                          ].join(" · "),
                                          style: const TextStyle(
                                              color: Colors.white70,
                                              fontSize: 12))
                                    ])),
                                Container(
                                    width: 64,
                                    height: 64,
                                    decoration: BoxDecoration(
                                        color: Colors.black45,
                                        borderRadius: BorderRadius.circular(16),
                                        border:
                                            Border.all(color: Colors.white24)),
                                    child: Icon(
                                        switch (scene) {
                                          WeatherScene.night =>
                                            Icons.nightlight_round,
                                          WeatherScene.cloudy => Icons.cloud,
                                          WeatherScene.rainy =>
                                            Icons.water_drop,
                                          WeatherScene.snowy => Icons.ac_unit,
                                          _ => Icons.wb_sunny
                                        },
                                        color: scene == WeatherScene.night
                                            ? Colors.amber.shade200
                                            : Colors.white,
                                        size: 32))
                              ])))
                    else
                      TextButton.icon(
                          onPressed: () => _fetchLiveWeather(),
                          icon: const Icon(Icons.refresh),
                          label: Text([
                            if (location.isNotEmpty) location,
                            ml ? 'കാലാവസ്ഥ' : 'Retry weather'
                          ].join(' · '))),
                    const SizedBox(height: 18),
                    _buildPlotSelectorAndCropStatusCard(languageCode),
                    _buildHomeIncomeSection(languageCode),
                    if (_weatherAlertMessage() != null) ...[
                      const SizedBox(height: 14),
                      Material(
                        color: const Color(0xFFFFF8E8),
                        borderRadius: BorderRadius.circular(16),
                        child: InkWell(
                          borderRadius: BorderRadius.circular(16),
                          onTap: () => Navigator.push(
                              context,
                              MaterialPageRoute(
                                  builder: (_) => const AlertsScreen())),
                          child: Container(
                            width: double.infinity,
                            padding: const EdgeInsets.symmetric(
                                horizontal: 14, vertical: 11),
                            decoration: BoxDecoration(
                              border:
                                  Border.all(color: const Color(0xFFFFD66B)),
                              borderRadius: BorderRadius.circular(16),
                            ),
                            child: Row(
                              children: [
                                const Icon(Icons.warning_amber_rounded,
                                    color: Color(0xFFB45309), size: 19),
                                const SizedBox(width: 9),
                                Expanded(
                                  child: Text(
                                    _weatherAlertMessage()!,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(
                                        color: Color(0xFF7C3E00), fontSize: 12),
                                  ),
                                ),
                                const Icon(Icons.chevron_right,
                                    color: Color(0xFFB45309)),
                              ],
                            ),
                          ),
                        ),
                      ),
                    ],

                    const SizedBox(height: 16),
                    Material(
                      color: Theme.of(context).cardColor,
                      borderRadius: BorderRadius.circular(18),
                      clipBehavior: Clip.antiAlias,
                      child: Column(children: [
                        ListTile(
                          leading: Icon(Icons.map_outlined,
                              color: Colors.green.shade800),
                          title:
                              Text(ml ? 'കൃഷിയിടത്തിന്റെ മാപ്പ്' : 'Farm map'),
                          trailing: const Icon(Icons.chevron_right),
                          onTap: () async {
                            final result =
                                await Navigator.push<FarmMapMeasurementResult>(
                                    context,
                                    MaterialPageRoute(
                                        builder: (_) =>
                                            const FarmMapMeasurementScreen(
                                                saveDirectlyToBackend: true)));
                            if (mounted && result?.savedToBackend == true) {
                              await _loadHomeCropEstimate();
                            }
                          },
                        ),
                        _shortcut(Icons.grass, l10n.dashboardActionCrop,
                            const CropAdvisoryScreen()),
                        _shortcut(
                            Icons.shopping_basket_outlined,
                            l10n.dashboardActionProducts,
                            const FarmerProductsScreen()),
                        _shortcut(
                            Icons.receipt_long_outlined,
                            l10n.dashboardActionOrders,
                            const FarmerOrdersScreen()),
                        _shortcut(
                            Icons.grid_view_rounded,
                            l10n.dashboardViewAllServices,
                            const AllServicesScreen()),
                      ]),
                    ),

                    if (_homePlotId != null)
                      OutlinedButton.icon(
                        onPressed: () => _teach(ml),
                        icon: const Icon(Icons.grass_rounded),
                        label: Text(
                            ml ? 'വിളവ് രേഖപ്പെടുത്തുക' : 'Record harvest'),
                      ),
                    _shortcut(
                        Icons.payments_outlined,
                        ml ? 'ലാഭം കണക്കാക്കുക' : 'Profit planner',
                        const ProfitIntelligenceScreen()),
                  ],
                ),
              ),
            ),
      bottomNavigationBar: SafeArea(
        top: false,
        child: SizedBox(
          height: 68,
          child: Stack(
            clipBehavior: Clip.none,
            alignment: Alignment.topCenter,
            children: [
              Positioned.fill(
                child: BottomNavigationBar(
                  currentIndex: _market ? 1 : 0,
                  type: BottomNavigationBarType.fixed,
                  selectedItemColor: Colors.green.shade800,
                  unselectedItemColor: Colors.grey.shade600,
                  selectedFontSize: 10,
                  unselectedFontSize: 10,
                  onTap: (index) {
                    if (index == 2) {
                      _toggleVoice();
                    }
                    if (index == 0 || index == 1) {
                      if (_reading != null) _read('');
                      setState(() => _market = index == 1);
                    }
                    if (index == 3) {
                      if (_market) {
                        _read(
                            _prices.currentState?.summary ?? l10n.marketTitle);
                        return;
                      }
                      final weather = _weatherData;
                      if (weather != null) {
                        _speakDashboardGreeting(weather);
                      } else {
                        TTSService.speak(context.l10n.appTitle);
                      }
                    }
                    if (index == 4) {
                      Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (_) => const ProfileScreen(),
                        ),
                      );
                    }
                  },
                  items: [
                    BottomNavigationBarItem(
                      icon: const Icon(Icons.home),
                      label: l10n.dashboardNavHome,
                    ),
                    BottomNavigationBarItem(
                      icon: const Icon(Icons.currency_rupee_rounded),
                      label: ml ? "വിലകൾ" : "Prices",
                    ),
                    BottomNavigationBarItem(
                      icon: const SizedBox(width: 24, height: 22),
                      label: languageCode == 'ml' ? 'സംസാരിക്കുക' : 'Voice',
                    ),
                    BottomNavigationBarItem(
                      icon: const Icon(Icons.volume_up_rounded),
                      label: languageCode == 'ml' ? 'കേൾക്കുക' : 'Listen',
                    ),
                    BottomNavigationBarItem(
                      icon: const Icon(Icons.person),
                      label: l10n.dashboardNavProfile,
                    ),
                  ],
                ),
              ),
              Positioned(
                top: -17,
                child: ValueListenableBuilder<VoiceInteractionState>(
                    valueListenable: VoiceNavigationService.stateNotifier,
                    builder: (_, voice, child) {
                      final active = _reading != null ||
                          voice == VoiceInteractionState.speaking ||
                          voice == VoiceInteractionState.listening;
                      return FloatingActionButton(
                        heroTag: 'dashboard_voice_button',
                        shape: const CircleBorder(
                            side: BorderSide(color: Colors.white, width: 3)),
                        elevation: 4,
                        backgroundColor: active
                            ? Colors.blue.shade700
                            : const Color(0xFF1B5E20),
                        foregroundColor: Colors.white,
                        onPressed: _toggleVoice,
                        child: Icon(
                            active ? Icons.stop_rounded : Icons.mic_rounded,
                            size: 26),
                      );
                    }),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildPlotSelectorAndCropStatusCard(String languageCode) {
    final ml = languageCode == 'ml';
    final plot = _activePlot;
    final showSwitcher = _availablePlots.length > 1;
    final showStatusQuestion = _plotNeedsCropStatusChoice && plot != null;
    if (!showSwitcher && !showStatusQuestion) {
      return const SizedBox.shrink();
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (showSwitcher) ...[
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: _availablePlots.map((p) {
                final selected = p.id != null && p.id == plot?.id;
                final acresText = p.acreage != null
                    ? ' · ${p.acreage!.toStringAsFixed(2)} ${ml ? "ഏക്കർ" : "ac"}'
                    : '';
                return Padding(
                  padding: const EdgeInsets.only(right: 8),
                  child: ChoiceChip(
                    selected: selected,
                    label: Text('${p.plotName}$acresText'),
                    selectedColor: const Color(0xFF1B5E20),
                    labelStyle: TextStyle(
                      color: selected ? Colors.white : const Color(0xFF1B5E20),
                      fontWeight: FontWeight.w600,
                      fontSize: 12,
                    ),
                    onSelected: (_) => _selectDashboardPlot(p),
                  ),
                );
              }).toList(),
            ),
          ),
          const SizedBox(height: 10),
        ],
        if (showStatusQuestion) ...[
          Card(
            key: const Key('plot_crop_status_prompt_card'),
            color: const Color(0xFFF1F8E9),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(18),
              side: BorderSide(color: Colors.green.shade300),
            ),
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      const Icon(Icons.agriculture,
                          color: Color(0xFF1B5E20), size: 20),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          ml
                              ? '"${plot.plotName}" എന്ന സ്ഥലത്ത് വിള വിതച്ചിട്ടുണ്ടോ?'
                              : 'Have you already grown a crop on "${plot.plotName}"?',
                          style: const TextStyle(
                            fontWeight: FontWeight.bold,
                            fontSize: 14,
                            color: Color(0xFF1B5E20),
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(
                    ml
                        ? 'ഇതുവരെ വിതച്ചിട്ടില്ലെങ്കിൽ ഏറ്റവും അനുയോജ്യമായ വിളകൾ നിർദ്ദേശിക്കാം.'
                        : 'Select not grown yet for alternate crop suggestions, or already grown to track your current crop.',
                    style: const TextStyle(fontSize: 12, color: Colors.black87),
                  ),
                  const SizedBox(height: 10),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      FilledButton.icon(
                        key: const Key('plot_not_grown_btn'),
                        onPressed: _updatingPlotCropStatus
                            ? null
                            : () => _answerPlotCropStatus(plot, sowed: false),
                        style: FilledButton.styleFrom(
                          backgroundColor: const Color(0xFF1B5E20),
                        ),
                        icon: const Icon(Icons.auto_awesome, size: 16),
                        label: Text(ml
                            ? 'ഇല്ല — വിള നിർദ്ദേശങ്ങൾ നൽകുക'
                            : 'No — Suggest alternate crops'),
                      ),
                      OutlinedButton.icon(
                        key: const Key('plot_already_grown_btn'),
                        onPressed: _updatingPlotCropStatus
                            ? null
                            : () => _answerPlotCropStatus(plot, sowed: true),
                        icon: const Icon(Icons.grass, size: 16),
                        label: Text(ml
                            ? 'അതെ — വിള വിതച്ചു'
                            : 'Yes — Already grown'),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),
        ],
      ],
    );
  }

  Widget _buildHomeIncomeSection(String languageCode) {
    final knowledgeBase = _homeKnowledgeBase;
    final plot = _homeMeasuredPlot;
    final crop = _activeHomeCrop;
    if (knowledgeBase != null && plot != null && crop != null) {
      final recommendations = knowledgeBase.allCrops
          .where((item) => item.cropId != crop.cropId)
          .take(3)
          .toList();
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          FrontPageIncomeCard(
            langCode: languageCode,
            plot: plot,
            kb: knowledgeBase,
            activeCrop: crop,
            isSowed: _homeIsSowed,
            onSelectCrop: _selectHomeCrop,
            onToggleSowed: _setHomeSowed,
            onSpeakText: (text) {
              _read(text);
            },
          ),
          if (!_homeIsSowed && recommendations.isNotEmpty) ...[
            const SizedBox(height: 8),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                        languageCode == 'ml'
                            ? 'നിങ്ങളുടെ കൃഷിയിടത്തിന് യോജിച്ച വിളകൾ'
                            : 'Crop ideas for your farm',
                        style: Theme.of(context).textTheme.titleMedium),
                    const SizedBox(height: 4),
                    Text(languageCode == 'ml'
                        ? 'മണ്ണ്, കാലാവസ്ഥ, വെള്ളം, ഇപ്പോഴത്തെ സീസൺ എന്നിവ പരിഗണിച്ച്'
                        : 'Based on your farm, weather, water and current season'),
                    for (final option in recommendations)
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        title: Text(option.cropNameEn),
                        subtitle: Text(option.rationaleLocal),
                        trailing: const Icon(Icons.chevron_right),
                        onTap: () => _selectHomeCrop(option),
                      ),
                  ],
                ),
              ),
            ),
          ],
          const SizedBox(height: 8),
          _buildHomeDataCoverage(),
          ExpansionTile(
            key: const PageStorageKey('compare_figures_kb'),
            title: Text(languageCode == 'ml'
                ? 'നിങ്ങളുടെ കണക്ക്'
                : 'Compare your own figures'),
            children: [
              ManualIncomePlan(
                  key: ValueKey(_store?.owner),
                  ml: languageCode == 'ml',
                  store: _store,
                  initialCrop:
                      resolveCropVideoScene(crop.cropId, crop.cropNameEn),
                  onRead: _read)
            ],
          ),
          const SizedBox(height: 12),
        ],
      );
    }

    final ml = languageCode == 'ml';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Card(
          key: const Key('home_crop_status_card'),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(20),
            side: BorderSide(color: Colors.green.shade200),
          ),
          child: Padding(
            padding: const EdgeInsets.all(18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(
                      _isHomeCropLoading
                          ? Icons.hourglass_top_rounded
                          : Icons.eco_outlined,
                      color: const Color(0xFF1B5E20),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        _isHomeCropLoading
                            ? (ml
                                ? 'വിള നിർദ്ദേശങ്ങൾ പരിശോധിക്കുന്നു…'
                                : 'Checking crop recommendations…')
                            : (_homeIsSowed
                                ? (ml
                                    ? 'നിലവിലെ വിള നിരീക്ഷണം'
                                    : 'Active crop tracking')
                                : (ml
                                    ? 'ഇതര വിള നിർദ്ദേശങ്ങൾ'
                                    : 'Alternate crop suggestions')),
                        style: const TextStyle(
                          fontWeight: FontWeight.bold,
                          fontSize: 16,
                          color: Color(0xFF1B5E20),
                        ),
                      ),
                    ),
                    if (!_isHomeCropLoading)
                      IconButton(
                        onPressed: _loadHomeCropEstimate,
                        tooltip: ml ? 'വീണ്ടും ശ്രമിക്കുക' : 'Retry',
                        icon: const Icon(Icons.refresh,
                            color: Color(0xFF1B5E20)),
                      ),
                  ],
                ),
                const SizedBox(height: 8),
                if (_isHomeCropLoading)
                  const LinearProgressIndicator(color: Color(0xFF1B5E20))
                else ...[
                  Text(
                    _homeCropMessage ??
                        (ml ? 'വിവരങ്ങൾ ലഭ്യമല്ല.' : 'Advisory data unavailable.'),
                    style: const TextStyle(fontSize: 13, color: Colors.black87),
                  ),
                  const SizedBox(height: 10),
                  _buildHomeDataCoverage(),
                  const SizedBox(height: 10),
                  FilledButton.icon(
                    onPressed: () => Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const CropAdvisoryScreen(),
                      ),
                    ),
                    style: FilledButton.styleFrom(
                      backgroundColor: const Color(0xFF1B5E20),
                    ),
                    icon: const Icon(Icons.grass, size: 18),
                    label: Text(ml
                        ? 'വിള ഉപദേശം തുറക്കുക'
                        : 'Open Crop Advisory'),
                  ),
                ],
              ],
            ),
          ),
        ),
        const SizedBox(height: 8),
        ExpansionTile(
          key: const PageStorageKey('compare_figures_fallback'),
          title: Text(ml ? 'നിങ്ങളുടെ കണക്ക്' : 'Compare your own figures'),
          children: [
            ManualIncomePlan(
              key: ValueKey(_store?.owner),
              ml: ml,
              store: _store,
              initialCrop: _manualCrop,
              onRead: _read,
              status: _homeCropMessage,
              onRetry: _isHomeCropLoading ? null : _loadHomeCropEstimate,
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildHomeDataCoverage() {
    const labels = <String, String>{
      'weather': 'Weather',
      'soil': 'Soil',
      'market': 'Market',
      'water': 'Water',
    };
    return Wrap(
      spacing: 8,
      runSpacing: 6,
      children: labels.entries.map((entry) {
        final raw = _homeDataStatus[entry.key];
        final status = entry.key == 'water'
            ? 'FARMER INPUT NEEDED'
            : (raw is Map
                ? (raw['status'] ?? 'UNKNOWN').toString()
                : 'UNKNOWN');
        final quality = raw is Map ? raw['data_quality']?.toString() : null;
        final available = status.toUpperCase() == 'AVAILABLE';
        return Chip(
          visualDensity: VisualDensity.compact,
          avatar: Icon(
            available ? Icons.check_circle_outline : Icons.info_outline,
            size: 16,
            color: available ? const Color(0xFF1B5E20) : Colors.orange.shade800,
          ),
          label: Text(
            '${entry.value}: ${status.toLowerCase()}${quality != null ? ' · ${quality.toLowerCase()}' : ''}',
          ),
          backgroundColor:
              available ? const Color(0xFFE8F5E9) : const Color(0xFFFFF3E0),
          side: BorderSide.none,
        );
      }).toList(growable: false),
    );
  }

  Widget _shortcut(IconData icon, String title, Widget screen) {
    return ListTile(
      leading: Icon(icon, color: Colors.green.shade800),
      title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
      trailing: const Icon(Icons.chevron_right),
      onTap: () =>
          Navigator.push(context, MaterialPageRoute(builder: (_) => screen)),
    );
  }
}
