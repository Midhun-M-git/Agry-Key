import '../services/mic_turn.dart';
import '../utils/crop_planning.dart';
import '../widgets/crop_reason.dart';
import '../widgets/crop_options.dart';
import '../widgets/decision_evidence.dart';
import '../utils/date_time_utils.dart';
import '../utils/decision_evidence_utils.dart';
import '../services/planting_cycle.dart';
import '../widgets/planting_picker.dart';
import 'ai_assistant_screen.dart';
import 'dart:async';
import 'package:connectivity_plus/connectivity_plus.dart';
import '../services/farm_store.dart';
import '../services/farm_location.dart';
import '../widgets/teach_ai.dart';
import '../utils/district_reference.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../l10n/app_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';
import '../core/api_config.dart';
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
import '../widgets/weather_alert_banner.dart';
import '../widgets/weather_video_banner.dart';

class DashboardScreen extends ConsumerStatefulWidget {
  const DashboardScreen({super.key});

  @override
  ConsumerState<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends ConsumerState<DashboardScreen> {
  final _optionsKey = GlobalKey<CropOptionsState>();
  Widget? _guide(String question) =>
      _optionsKey.currentState?.voiceGuide(question);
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
  CropIncomePrediction? _activeHomeCrop;
  Map<String, dynamic> _homeDataStatus = const {};
  bool _isHomeCropLoading = false;
  String? _homeCropMessage;
  bool? _cropSowed;
  bool _savingPlanting = false;
  String? _planted;
  bool get _homeIsSowed => _planted != null;

  void _restorePlanting(String? key, String? reported, [bool? sowed]) {
    _cropSowed = sowed;
    _homePrefsKey = key;
    _planted = sowed == false
        ? null
        : sowed == true || key == null || _store == null
            ? reported
            : plantedCrop(_store!.prefs, key, reported);
    final kb = _homeKnowledgeBase;
    _activeHomeCrop = _planted == null
        ? kb?.recommendedCrop
        : kb?.allCrops
            .where((c) => sameCrop(_planted, c.cropId, c.cropNameEn))
            .firstOrNull;
  }

  String? _homePrefsKey;
  FarmStore? _store;
  StreamSubscription<List<ConnectivityResult>>? _network;
  String? _savedAt;
  bool _networkFailed = false;
  Timer? _retryFarm;

  void _deferRefresh() {
    _networkFailed = true;
    _retryFarm ??= Timer(const Duration(seconds: 30), () {
      if (mounted &&
          _networkFailed &&
          ModalRoute.of(context)?.isCurrent == true) {
        unawaited(_loadHomeCropEstimate());
      }
    });
  }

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
  bool _fetchingAdvice = false;
  int _plantingRevision = 0;
  CropVideoScene? _manualCrop;

  Future<void> _restore() async {
    _store = await FarmStore.open();
    if (!mounted || _store == null) return;
    unawaited(_store!.flush());
    try {
      _network = Connectivity().onConnectivityChanged.listen((connections) {
        if (connections.any((c) => c != ConnectivityResult.none)) {
          unawaited(_store!.flush());
          if ((_networkFailed || _savedAt != null) && mounted && !_refreshing) {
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
      final saved = tryParseTimestamp(snap['time']);
      final savedAge = saved == null ? null : DateTime.now().difference(saved);
      final fresh = savedAge != null &&
          !savedAge.isNegative &&
          savedAge < const Duration(hours: 24);
      final kb = fresh
          ? _knowledgeBaseFromAutoRecommendation(result,
              areaAcres: area, location: loc, district: district)
          : null;
      final profileId = snap['profileId'] ?? AppState.farmerProfileId;
      final key = profileId == null
          ? null
          : 'agrykey_home_sowed_${profileId}_${snap["id"]}';
      final weather = _store!.read('weather_${snap["id"]}');
      setState(() {
        _homePlotId = snap['id'];
        _homeMeasuredPlot = plot;
        _homeDataStatus = fresh
            ? {
                ..._evidenceStatus(result),
                'plot_soil': snap['plot_soil'],
                'irrigation': snap['irrigation'],
                'lab_ph': snap['lab_ph']
              }
            : {};
        _homeKnowledgeBase = kb;
        _restorePlanting(
            key, snap['reported'] as String?, snap['cropSowed'] as bool?);
        _savedAt = saved?.toLocal().toString().substring(0, 16);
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

  Future<void> _finishCycle(bool ml) async {
    final key = _homePrefsKey;
    final crop = _planted;
    if (key == null || crop == null) return;
    final done = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
                title: Text(ml
                    ? 'വിളവെടുപ്പ് പൂർത്തിയായോ?'
                    : 'Finished harvesting $crop?'),
                content: Text(ml
                    ? 'വിളവ് രേഖപ്പെടുത്താതെ അടുത്ത വിള നിർദേശിക്കും.'
                    : 'Start planning the next crop without recording a yield.'),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(ctx, false),
                      child: Text(ml ? 'റദ്ദാക്കുക' : 'Cancel')),
                  FilledButton(
                      onPressed: () => Navigator.pop(ctx, true),
                      child: Text(ml ? 'പൂർത്തിയായി' : 'Finish cycle')),
                ]));
    if (done != true || !mounted || key != _homePrefsKey || crop != _planted) {
      return;
    }
    await _savePlanting(key, null);
    if (mounted && !_homeIsSowed) await _loadHomeCropEstimate();
  }

  Future<void> _teach(bool ml) async {
    final id = _homePlotId;
    if (id == null) return;
    final key = _homePrefsKey;
    final message = await showModalBottomSheet<String>(
        context: context,
        isScrollControlled: true,
        builder: (_) => TeachAI(
            plotId: id,
            ml: ml,
            planted: _activeHomeCrop != null && _homeIsSowed
                ? _activeHomeCrop!.cropId
                : _planted,
            onCompleted: () async {
              if (key == null || key != _homePrefsKey || !mounted) return;
              await _savePlanting(key, null);
              if (mounted && !_homeIsSowed) unawaited(_loadHomeCropEstimate());
            }));
    if (mounted && message != null) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }

  @override
  void initState() {
    super.initState();
    VoiceNavigationService.errorNotifier.addListener(_showVoiceError);
    VoiceNavigationService.plantingRequest.addListener(_voicePlanting);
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
    _retryFarm?.cancel();
    _network?.cancel();
    VoiceNavigationService.errorNotifier.removeListener(_showVoiceError);
    VoiceNavigationService.plantingRequest.removeListener(_voicePlanting);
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
                _homeMeasuredPlot!.areaAcres !=
                    profile.primaryPlot?.planningAcres ||
                _homeMeasuredPlot!.location.district !=
                    AppState.activeFarm.district ||
                _homeMeasuredPlot!.lat != AppState.activeFarm.latitude ||
                _homeMeasuredPlot!.lng != AppState.activeFarm.longitude)) {
          _homeKnowledgeBase = null;
          _homeMeasuredPlot = null;
          _homePlotId = null;
          _restorePlanting(null, null);
          _homeDataStatus = {};
          _activeHomeCrop = null;
          _savedAt = null;
        }
        final plot = profile.primaryPlot;
        if (plot != null && plot.id != null && _store != null) {
          setState(() {
            _homePlotId = plot.id;
            final acres = plot.planningAcres;
            final farm = AppState.activeFarm;
            if (_homeMeasuredPlot == null &&
                acres != null &&
                acres > 0 &&
                farm.district.isNotEmpty &&
                farm.state.isNotEmpty) {
              _homeMeasuredPlot = MeasuredPlot(
                areaAcres: acres,
                lat: plot.latitude,
                lng: plot.longitude,
                location: DetectedLocation(
                    locality: farm.district,
                    district: farm.district,
                    state: farm.state,
                    formattedAddress: '${farm.district}, ${farm.state}'),
              );
              _homeDataStatus = {'plot_soil': plot.soilType};
            }
            _restorePlanting(
                'agrykey_home_sowed_${profile.farmerProfileId}_${plot.id}',
                plot.currentCrop ?? plot.cropsCurrentlyGrown.firstOrNull,
                plot.cropSowed);
          });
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
    final keepStatus = _networkFailed && _homeCropMessage != null;
    _networkFailed = false;
    setState(() {
      _isHomeCropLoading = _homeKnowledgeBase == null;
      if (!keepStatus) _homeCropMessage = null;
    });

    try {
      final profile =
          await ref.read(savedFarmProfileProvider.notifier).refresh();
      if (!mounted) return;

      if (profile == null) {
        _homePlotId = null;
        _savedAt = null;
        _homeDataStatus = {};
        _restorePlanting(null, null);
        await _store?.prefs.remove(_store!.key('home'));
        if (!mounted) return;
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

      final plot = profile.primaryPlot;
      final profileKey = plot == null
          ? null
          : 'agrykey_home_sowed_${profile.farmerProfileId}_${plot.id}';
      final reported =
          plot?.currentCrop ?? plot?.cropsCurrentlyGrown.firstOrNull;
      final areaAcres =
          plot == null ? profile.totalAcreage : plot.planningAcres;
      if (_homePlotId != plot?.id ||
          (_homeMeasuredPlot != null &&
              (_homeMeasuredPlot!.areaAcres != areaAcres ||
                  _homeMeasuredPlot!.lat != AppState.activeFarm.latitude ||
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
        _restorePlanting(null, null);
        _savedAt = null;
        await _store?.prefs.remove(_store!.key('home'));
      }
      if (!mounted) return;
      setState(() => _restorePlanting(profileKey, reported, plot?.cropSowed));
      _fetchLiveWeather();
      if (areaAcres == null || areaAcres <= 0) {
        if (!mounted) return;
        setState(() {
          _homeKnowledgeBase = null;
          _homeMeasuredPlot = null;
          _homeCropMessage = ml
              ? 'സ്ഥലത്തിന്റെ അതിർത്തി സ്ഥിരീകരിക്കുക.'
              : 'Confirm your plot boundary to estimate income.';
          _isHomeCropLoading = false;
        });
        return;
      }

      final farm = AppState.activeFarm;
      final district =
          farm.district.trim().isEmpty ? profile.district ?? '' : farm.district;
      final state =
          farm.state.trim().isEmpty ? profile.state ?? '' : farm.state;
      final latitude = farm.latitude == 0 ? null : farm.latitude;
      final longitude = farm.longitude == 0 ? null : farm.longitude;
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
        _homeMeasuredPlot = measuredPlot;
        _homePlotId = plot?.farmerConfirmed == true ? plot?.id : null;
      });
      final pid = _homePlotId;
      if (pid != null) {
        _homeDataStatus = {
          ..._homeDataStatus,
          'plot_soil': plot?.soilType,
          'irrigation': profile.irrigationAvailableInferred,
        };
      }
      if (pid != null) unawaited(_cacheCatalog(pid));
      Map<String, dynamic> result;
      final plantingRevision = _plantingRevision;
      _fetchingAdvice = true;
      try {
        result = await ref.read(decisionServiceProvider).autoRecommendCrops(
              backgroundRefresh: true,
              plotId: _homePlotId,
              originalCrop: _planted,
              latitude: latitude,
              longitude: longitude,
              village: _homePlotId == null ? profile.village : null,
              subDistrict: _homePlotId == null ? profile.subDistrict : null,
              district: district.isNotEmpty ? district : null,
              state: state.isNotEmpty ? state : null,
              locationSource: plot?.measurementSource ?? 'SAVED_FARM_PROFILE',
              farmArea: areaAcres,
              areaUnit: 'acres',
            );
      } catch (e) {
        debugPrint('Crop service unavailable: $e');
        if (!mounted) return;
        if (e is ApiException &&
            (e.isNetworkError || (e.statusCode ?? 0) >= 500)) {
          _deferRefresh();
        }
        setState(() => _homeCropMessage = ml
            ? 'വിള നിർദേശം ഇപ്പോൾ ലഭ്യമല്ല. വീണ്ടും ശ്രമിക്കുക.'
            : 'Crop service unavailable. Retry for a live suggestion.');
        return;
      }
      if (!mounted ||
          _homePrefsKey != profileKey ||
          _plantingRevision != plantingRevision) {
        return;
      }
      final dataStatus = _evidenceStatus(result);
      final lab = profile.latestSoilHealthCard;
      dataStatus['plot_soil'] = plot?.soilType;
      dataStatus['irrigation'] = profile.irrigationAvailableInferred;
      if (lab?.plotId == pid &&
          pid != null &&
          lab?.issueDate != null &&
          DateTime.now().difference(lab!.issueDate!).inDays >= 0 &&
          DateTime.now().difference(lab.issueDate!).inDays <= 365) {
        dataStatus['lab_ph'] = lab.phLevel;
      }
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
          'plot_soil': dataStatus['plot_soil'],
          'irrigation': dataStatus['irrigation'],
          'lab_ph': dataStatus['lab_ph'],
          'reported': reported,
          'cropSowed': plot?.cropSowed,
          'acres': areaAcres,
          'lat': latitude,
          'lng': longitude,
          'district': district,
          'state': state,
          'time': DateTime.now().toUtc().toIso8601String(),
          'result': {
            'data_collection_status': result['data_collection_status'],
            'recommendation_status': result['recommendation_status'],
            'seasonal_crop_ideas': result['seasonal_crop_ideas'],
            'crop_financial_gate_results':
                result['crop_financial_gate_results'],
            'stale_warnings': result['stale_warnings'],
            'recommended_alternatives': result['recommended_alternatives']
          }
        });
      }
      if (!mounted ||
          _homePrefsKey != profileKey ||
          _plantingRevision != plantingRevision) {
        return;
      }
      setState(() {
        _savedAt = null;
        _retryFarm?.cancel();
        _retryFarm = null;
        _homeKnowledgeBase = knowledgeBase;
        _homeMeasuredPlot = measuredPlot;
        _restorePlanting(profileKey, reported, plot?.cropSowed);
        _homeDataStatus = dataStatus;
        _homeCropMessage = knowledgeBase == null
            ? (ml
                ? 'വരുമാനം കണക്കാക്കാൻ വിവരങ്ങൾ പോരാ.'
                : 'More data is needed to estimate income.')
            : null;
        _isHomeCropLoading = false;
      });
    } catch (e) {
      if (!mounted) return;
      if (e is ApiException &&
          (e.isNetworkError || (e.statusCode ?? 0) >= 500)) {
        _deferRefresh();
        setState(() => _homeCropMessage = ml
            ? 'സെർവറുമായി ബന്ധപ്പെടാനായില്ല. വീണ്ടും ശ്രമിക്കുക.'
            : (_homePlotId == null
                ? 'Farm server unavailable. Retry to load your plot.'
                : 'Using your saved plot. Retry for a live suggestion.'));
        return;
      }
      if (_savedAt != null) return;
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
      _fetchingAdvice = false;
      if (mounted) {
        setState(() => _isHomeCropLoading = false);
      }
    }
  }

  Future<void> _cacheCatalog(int id) async {
    try {
      final catalog = await ApiService.requestJson(
          method: 'GET', endpoint: '/api/v1/learning/status/$id');
      await _store?.save('catalog_$id', catalog);
    } catch (_) {}
  }

  Map<String, dynamic> _evidenceStatus(Map<String, dynamic> result) {
    final raw = result['data_collection_status'];
    final alternatives = result['recommended_alternatives'];
    return {
      if (raw is Map) ...Map<String, dynamic>.from(raw),
      if (result['recommendation_status'] is String)
        'recommendation_status': result['recommendation_status'],
      'seasonal_crop_ideas': seasonalCropIdeasFromResponse(result),
      'explicit_ideas': result['seasonal_crop_ideas'] is List,
      'geo_resolution_status': result['geo_resolution_status'],
      'crop_financial_gate_results': result['crop_financial_gate_results'],
      'stale_warnings': result['stale_warnings'],
      if (alternatives is List)
        'byCrop': {
          for (final item in alternatives.whereType<Map>())
            if (isVerifiedFinancialScenario(item) && item['crop_id'] != null)
              item['crop_id']: item,
        },
    };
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
      if (!isVerifiedFinancialScenario(item)) continue;
      final net = (item['expected_net_profit_inr'] as num).round();
      final cost = (item['total_cultivation_cost_inr'] as num).round();
      final pricePerTonne =
          (item['expected_price_inr_per_tonne'] as num?)?.toDouble();
      final cropName = (item['crop_name'] ?? '').toString();
      if (cropName.trim().isEmpty) continue;

      crops.add(CropIncomePrediction(
        cropId: (item['crop_id'] ?? cropName).toString(),
        cropNameEn: cropName,
        cropNameLocal: cropName,
        seasonSuitability: '',
        durationDays: (item['crop_duration_days'] as num?)?.toInt(),
        waterNeed: null,
        suitabilityScore: null,
        marketPriceInrPerKg:
            pricePerTonne != null ? pricePerTonne / 1000 : null,
        grossRevenueInr: net + cost,
        fuelAndMachineryInr: null,
        totalInputCostInr: cost,
        expectedNetIncomeInr: net,
        rationaleLocal: [
          if (item['explanation'] is String) item['explanation'],
          if (item['conservative_return_inr'] is num)
            'Downside scenario ₹${item["conservative_return_inr"]}',
          if (item['main_risks'] is List)
            ...(item['main_risks'] as List).take(2),
          if (item['forecast_model'] != null)
            'Price model ${item["forecast_model"]}',
        ].join(' · '),
        districtAcreSharePct: null,
      ));
    }
    if (crops.isEmpty) return null;
    // Preserve the risk-aware ranking supplied by the decision service.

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

  void _voicePlanting() {
    final name = VoiceNavigationService.plantingRequest.value;
    if (mounted && name != null && ModalRoute.of(context)?.isCurrent == true) {
      _choosePlanting(name);
    }
  }

  Future<void> _choosePlanting([String? name]) async {
    final key = _homePrefsKey;
    if (key == null || _savingPlanting) return;
    final ml = context.l10n.isMalayalam;
    final pid = _homePlotId;

    if (!mounted || key != _homePrefsKey) return;
    final options = <String, String>{
      for (final c in _homeKnowledgeBase?.allCrops ?? <CropIncomePrediction>[])
        c.cropId: c.cropNameEn,
      for (final c in (_store?.read('catalog_$pid')?['crops'] as List? ?? [])
          .whereType<Map>())
        if (c['id'] != null && c['name'] != null)
          c['id'].toString(): c['name'].toString(),
    };
    final choice = await showModalBottomSheet<String>(
        context: context,
        isScrollControlled: true,
        builder: (ctx) =>
            PlantingPicker(options: options, ml: ml, initial: name ?? ""));
    if (choice == null || !mounted || key != _homePrefsKey) return;
    await _savePlanting(key, choice);
  }

  Future<void> _savePlanting(String key, String? choice) async {
    final id = _homePlotId;
    if (id == null || key != _homePrefsKey || _savingPlanting) return;
    setState(() => _savingPlanting = true);
    try {
      final saved = await ref
          .read(decisionServiceProvider)
          .updatePlotCropStatus(id,
              cropSowed: choice != null, currentCrop: choice);
      if (!mounted || key != _homePrefsKey) return;
      setState(() {
        _plantingRevision++;
        _restorePlanting(key, saved.currentCrop, saved.cropSowed);
      });
      final snapshot = _store?.read('home');
      if (snapshot != null && snapshot['id'] == id) {
        await _store?.save('home', {
          ...snapshot,
          'reported': saved.currentCrop,
          'cropSowed': saved.cropSowed
        });
      }
    } catch (_) {
      if (!mounted || key != _homePrefsKey) return;
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('Could not save planting status. Please retry.')));
    } finally {
      if (mounted) setState(() => _savingPlanting = false);
    }
  }

  void _selectHomeCrop(CropIncomePrediction crop) {
    if (!_homeIsSowed) setState(() => _activeHomeCrop = crop);
  }

  void _speakDashboardGreeting(WeatherData weather) {
    if (!mounted) return;
    final l10n = context.l10n;
    final loc = _weatherLocation ??
        "${AppState.activeFarm.district}, ${AppState.activeFarm.state}";
    final temp = "${weather.temperature.toStringAsFixed(1)}°C";
    final weatherAlert = resolveHighestWeatherAlert(
      _weatherData,
      ml: l10n.isMalayalam,
    );
    _read([
      l10n.dashboardVoiceGreeting(loc, temp),
      weatherCondition(weather.condition, l10n.isMalayalam),
      if (weatherAlert != null) weatherAlert.spokenText,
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
    _openSiriVoiceSheet();
  }

  void _openSiriVoiceSheet() {
    final screenName = _market ? 'market' : 'dashboard';
    VoiceNavigationService.lastTranscriptNotifier.value = '';
    VoiceNavigationService.lastResponseNotifier.value = '';
    VoiceNavigationService.errorNotifier.value = null;

    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (sheetCtx) => _SiriVoiceSheet(
        guide: _guide,
        ml: context.l10n.isMalayalam,
        screenName: screenName,
        plantedCrop: _planted,
        ref: ref,
      ),
    ).whenComplete(() {
      if (VoiceNavigationService.isListening) {
        VoiceNavigationService.stopListening();
      }
    });

    VoiceNavigationService.startListening(
      guide: _guide,
      context: context,
      ref: ref,
      currentScreenName: screenName,
      stayInOverlay: true,
    );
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

  String _formatSavedTimestamp(Object? raw) {
    if (raw == null) return '';
    final dt = raw is DateTime ? raw : DateTime.tryParse(raw.toString());
    if (dt == null) return raw.toString();
    final local = dt.toLocal();
    String two(int n) => n.toString().padLeft(2, '0');
    return '${local.year}-${two(local.month)}-${two(local.day)} ${two(local.hour)}:${two(local.minute)}';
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

    final activeAlert = resolveHighestWeatherAlert(_weatherData, ml: ml);
    final savedLocation =
        location.isEmpty ? AppState.userLocation.trim() : location;
    return Scaffold(
      backgroundColor: scaffoldTintForAlert(
        activeAlert?.level ?? WeatherAlertLevel.none,
      ),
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
        foregroundColor: Colors.white,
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
            Row(mainAxisSize: MainAxisSize.min, children: [
              if (ApiConfig.isGitHubDistribution)
                IconButton(
                  key: const Key('home_check_updates'),
                  tooltip: 'Check for updates',
                  onPressed: () =>
                      UpdateService.checkForUpdate(context, manual: true),
                  icon: const Icon(Icons.system_update_alt, size: 20),
                  color: Colors.white,
                ),
              IconButton(
                tooltip: languageCode == 'ml' ? 'Switch to English' : 'മലയാളം',
                onPressed: () => ref.read(localeProvider.notifier).setLocale(
                      Locale(languageCode == 'ml' ? 'en' : 'ml'),
                    ),
                icon: const Icon(Icons.language, size: 20),
                color: Colors.white,
              )
            ])
          else
            Row(mainAxisSize: MainAxisSize.min, children: [
              if (ApiConfig.isGitHubDistribution)
                IconButton(
                  key: const Key('home_check_updates'),
                  tooltip: 'Check for updates',
                  onPressed: () =>
                      UpdateService.checkForUpdate(context, manual: true),
                  icon: const Icon(Icons.system_update_alt, size: 20),
                  color: Colors.white,
                ),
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
              )
            ]),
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
                      Padding(
                        padding: const EdgeInsets.only(bottom: 8),
                        child: Text(
                            '${ml ? "സൂക്ഷിച്ച വിവരം" : "Saved data"} · ${_formatSavedTimestamp(_savedAt ?? _weatherData?.updatedAt)}',
                            style: TextStyle(
                                fontSize: 12, color: Colors.grey.shade700)),
                      ),

                    /// Weather Video Banner
                    if (_weatherFarm == null &&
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
                                  if (savedLocation.isNotEmpty)
                                    Text(savedLocation,
                                        textAlign: TextAlign.center,
                                        style: const TextStyle(
                                            color: Colors.white)),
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
                                              color: Color(0xFFF1F8E9),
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
                                              color: Color(0xFFF1F8E9),
                                              fontSize: 12)),
                                      if (_weatherData!.feelsLike != null ||
                                          _weatherData!.updatedAt != null)
                                        Text(
                                          [
                                            if (_weatherData!.feelsLike != null)
                                              '${ml ? "അനുഭവപ്പെടുന്നത്" : "Feels like"} ${_weatherData!.feelsLike!.round()}°C',
                                            if (_weatherData!.updatedAt != null)
                                              '${_weatherCached ? (ml ? "സൂക്ഷിച്ച വിവരം" : "Saved") : (ml ? "പുതുക്കിയത്" : "Updated")} ${_formatSavedTimestamp(_weatherData!.updatedAt!)}',
                                            'Open-Meteo',
                                          ].join(" · "),
                                          maxLines: 2,
                                          overflow: TextOverflow.ellipsis,
                                          style: const TextStyle(
                                              color: Color(0xFFF1F5F9),
                                              fontSize: 11.5),
                                        ),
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
                          label:
                              Column(mainAxisSize: MainAxisSize.min, children: [
                            if (savedLocation.isNotEmpty) Text(savedLocation),
                            Text(ml ? 'കാലാവസ്ഥ' : 'Retry weather')
                          ])),
                    if (activeAlert != null) ...[
                      const SizedBox(height: 12),
                      WeatherAlertBanner(
                        alert: activeAlert,
                        ml: ml,
                        onTap: () => Navigator.push(
                          context,
                          MaterialPageRoute(
                            builder: (_) => const AlertsScreen(),
                          ),
                        ),
                        onListen: () => _read(activeAlert.spokenText),
                      ),
                    ],
                    const SizedBox(height: 16),
                    if (_homePlotId != null &&
                        _homePrefsKey != null &&
                        _cropSowed == null &&
                        !_homeIsSowed &&
                        !_networkFailed)
                      Card(
                        key: const Key('plot_crop_status_prompt_card'),
                        child: Padding(
                          padding: const EdgeInsets.all(12),
                          child: Column(children: [
                            Text(ml
                                ? 'ഈ സ്ഥലത്ത് വിള നട്ടിട്ടുണ്ടോ?'
                                : 'Have you planted this plot?'),
                            Wrap(spacing: 8, children: [
                              OutlinedButton(
                                  key: const Key('plot_not_grown_btn'),
                                  onPressed: _savingPlanting ||
                                          (_refreshing && !_fetchingAdvice)
                                      ? null
                                      : () =>
                                          _savePlanting(_homePrefsKey!, null),
                                  child: Text(ml ? 'ഇല്ല' : 'Not yet')),
                              FilledButton(
                                  key: const Key('plot_already_grown_btn'),
                                  onPressed: _savingPlanting ||
                                          (_refreshing && !_fetchingAdvice)
                                      ? null
                                      : _choosePlanting,
                                  child:
                                      Text(ml ? 'നട്ടു' : 'Yes, select crop')),
                            ]),
                          ]),
                        ),
                      ),
                    _buildHomeIncomeSection(languageCode),
                    DecisionEvidence(
                      malayalam: ml,
                      status: _homeDataStatus,
                      price: _homeDataStatus['byCrop']
                              ?[_activeHomeCrop?.cropId] ??
                          const {},
                    ),
                    if (_homeIsSowed && _homePrefsKey != null)
                      TextButton.icon(
                          onPressed: () => _finishCycle(ml),
                          icon: const Icon(Icons.check_circle_outline),
                          label: Text(ml
                              ? 'വിളവെടുപ്പ് പൂർത്തിയായി'
                              : 'Finish cycle without recording yield')),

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
                        _shortcut(
                            Icons.forum_outlined,
                            ml ? 'AI സഹായി (ചാറ്റ്)' : 'AI chat assistant',
                            AIAssistantScreen(plantedCrop: _planted)),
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
          height: 74,
          child: Stack(
            clipBehavior: Clip.none,
            alignment: Alignment.topCenter,
            children: [
              Positioned(
                left: 0,
                right: 0,
                bottom: 0,
                child: BottomNavigationBar(
                  currentIndex: _market ? 1 : 0,
                  type: BottomNavigationBarType.fixed,
                  selectedItemColor: Colors.green.shade800,
                  unselectedItemColor: Colors.grey.shade700,
                  selectedFontSize: 9.5,
                  unselectedFontSize: 9.5,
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
                top: -22,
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

  Widget _buildHomeIncomeSection(String languageCode) {
    final plot = _homeMeasuredPlot;
    final now =
        DateTime.now().toUtc().add(const Duration(hours: 5, minutes: 30));
    final weatherAt = _weatherData?.updatedAt;
    final recent = weatherAt != null &&
        DateTime.now().difference(weatherAt).inMinutes.abs() < 120;
    final planning = plot == null
        ? _homeDataStatus
        : planningStatus(_homeDataStatus,
            state: plot.location.state,
            acres: plot.areaAcres,
            month: now.month,
            temperature:
                recent && !_weatherCached ? _weatherData?.temperature : null);
    if (plot != null) {
      addDistrictReference(planning, plot.location.district, _homePlotId);
    }
    if (plot != null && recent && !_weatherCached && _weatherData != null) {
      final data = planning['telemetry'] as Map;
      final daily = _weatherData!.forecast;
      final outlook =
          Map<String, dynamic>.from(data['crop_outlook'] as Map? ?? const {});
      for (final id in (data['seasonal_candidates'] as List? ?? const [])
          .whereType<String>()) {
        final previous = outlook[id] as Map? ?? const {};
        if ((previous['forecast_days'] ?? 0) > 0) continue;
        final range = data['seasonal_details']?[id]?['temperature_range_c'] ??
            const {
              'banana': [16, 38],
              'paddy': [18, 37],
              'tapioca': [20, 38],
              'groundnut': [20, 38],
              'ginger': [18, 35]
            }[id];
        if (range is! List || range.length != 2) continue;
        int days = 0, within = 0;
        for (final row in daily.take(7)) {
          final day =
              now.add(Duration(days: days)).toIso8601String().substring(0, 10);
          if (row.date != day ||
              row.minTemp == 0 ||
              row.maxTemp == 0 ||
              row.minTemp > row.maxTemp) {
            break;
          }
          days++;
          if (row.minTemp >= range[0] && row.maxTemp <= range[1]) within++;
        }
        if (days > 0) {
          outlook[id] = {
            ...previous,
            'district': plot.location.district,
            'as_of': now.toIso8601String().substring(0, 10),
            'forecast_days': days,
            'temperature_days_in_range': within
          };
        }
      }
      data['crop_outlook'] = outlook;
    }
    Widget options() => Padding(
          padding: const EdgeInsets.symmetric(vertical: 12),
          child: CropOptions(
            key: _optionsKey,
            status: {
              ...planning,
              'plot_id': _homePlotId,
              'plot_district': plot?.location.district,
              if (recent && !_weatherCached)
                'recent_temperature': _weatherData?.temperature
            },
            current: _planted ?? _activeHomeCrop?.cropId,
            ml: languageCode == 'ml',
            onAsk: (name) => Navigator.push(
                context,
                MaterialPageRoute(
                  builder: (_) => AIAssistantScreen(
                    plantedCrop: _planted,
                    initialQuestion: languageCode == 'ml'
                        ? '$name കൃഷി ചെയ്യുന്നതിന് മുമ്പ് എന്തൊക്കെ പരിശോധിക്കണം?'
                        : 'What should I check before choosing $name for my next crop?',
                  ),
                )),
          ),
        );
    final knowledgeBase = _homeKnowledgeBase;
    final crop = _activeHomeCrop;
    if (knowledgeBase != null && plot != null && crop != null) {
      final recommendations = knowledgeBase.allCrops
          .where((item) =>
              !sameCrop(crop.cropId, item.cropId, item.cropNameEn) &&
              !sameCrop(_planted, item.cropId, item.cropNameEn))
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
            onPlant: _homePrefsKey == null ? null : _choosePlanting,
            onSpeakText: (text) {
              _read(text);
            },
          ),
          if (!_homeIsSowed)
            Card(
              color: const Color(0xfff2f8f3),
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: CropReason(
                  key: ObjectKey(_homeDataStatus['byCrop']?[crop.cropId]),
                  name: crop.cropNameEn,
                  id: crop.cropId,
                  acres: knowledgeBase.plotAreaAcres,
                  status: _homeDataStatus,
                  item: _homeDataStatus['byCrop']?[crop.cropId] ?? const {},
                  best: crop.cropId == knowledgeBase.recommendedCrop.cropId,
                  ml: languageCode == 'ml',
                ),
              ),
            ),
          if (_homeIsSowed || recommendations.isEmpty) options(),
          if (!_homeIsSowed && recommendations.isNotEmpty) ...[
            const SizedBox(height: 12),
            Container(
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(20),
                border: Border.all(color: const Color(0xFFD7E8DC)),
                boxShadow: [
                  BoxShadow(
                    color: const Color(0xFF1B5E20).withValues(alpha: 0.06),
                    blurRadius: 14,
                    offset: const Offset(0, 6),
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
                          color: const Color(0xFFE8F5E9),
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: const Icon(Icons.eco_rounded,
                            color: Color(0xFF1B5E20), size: 20),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              languageCode == 'ml'
                                  ? 'നിങ്ങളുടെ കൃഷിയിടത്തിന് യോജിച്ച വിളകൾ'
                                  : 'Crop ideas for your farm',
                              style: Theme.of(context)
                                  .textTheme
                                  .titleMedium
                                  ?.copyWith(
                                    fontWeight: FontWeight.w800,
                                    color: const Color(0xFF12251D),
                                  ),
                            ),
                            const SizedBox(height: 2),
                            Text(
                              languageCode == 'ml'
                                  ? 'സീസൺ അടിസ്ഥാനത്തിലുള്ള സാധ്യതകൾ മാത്രം; പൊരുത്തവും ലാഭവും സ്ഥിരീകരിച്ചിട്ടില്ല.'
                                  : 'Season-window candidates only; full suitability and profit are not confirmed.',
                              style: TextStyle(
                                fontSize: 12.5,
                                color: Colors.grey.shade700,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  for (final option in recommendations)
                    Container(
                      margin: const EdgeInsets.only(top: 8),
                      decoration: BoxDecoration(
                        color: const Color(0xFFF5FAF5),
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: const Color(0xFFE0EDE4)),
                      ),
                      child: Material(
                        type: MaterialType.transparency,
                        borderRadius: BorderRadius.circular(14),
                        clipBehavior: Clip.antiAlias,
                        child: ListTile(
                          shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(14)),
                          contentPadding: const EdgeInsets.symmetric(
                              horizontal: 14, vertical: 4),
                          leading: Container(
                            width: 36,
                            height: 36,
                            decoration: BoxDecoration(
                              color: const Color(0xFF1B5E20)
                                  .withValues(alpha: 0.12),
                              borderRadius: BorderRadius.circular(10),
                            ),
                            child: const Icon(Icons.agriculture_rounded,
                                color: Color(0xFF1B5E20), size: 20),
                          ),
                          title: Text(
                            option.cropNameEn,
                            style: const TextStyle(
                              fontWeight: FontWeight.w700,
                              color: Color(0xFF12251D),
                            ),
                          ),
                          subtitle: Text(
                            option.rationaleLocal,
                            style: TextStyle(
                              fontSize: 12.5,
                              color: Colors.grey.shade700,
                              height: 1.35,
                            ),
                          ),
                          trailing: const Icon(Icons.chevron_right_rounded,
                              color: Color(0xFF1B5E20)),
                          onTap: () => _selectHomeCrop(option),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ],
          const SizedBox(height: 8),
          if (_homeDataStatus['soil'] is Map &&
              _homeDataStatus['soil']['source_classification'] ==
                  'SOILGRIDS_SPATIAL_ESTIMATE')
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(
                languageCode == 'ml'
                    ? 'പ്രാദേശിക മണ്ണ്, വിപണി വിവരങ്ങളുടെ അടിസ്ഥാനത്തിലുള്ള അനുമാന കണക്ക് (SoilGrids v2.0, CC BY 4.0).'
                    : 'Estimated using regional weather & SoilGrids v2.0 (CC BY 4.0) soil data.',
                style: TextStyle(fontSize: 11.5, color: Colors.grey.shade600),
              ),
            ),
          ExpansionTile(
            key: const PageStorageKey<String>('compare-farm-figures'),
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
    final hasOptions = plot != null &&
        (planning['telemetry']?['seasonal_candidates'] is List ||
            (planning['byCrop'] is Map &&
                (planning['byCrop'] as Map).isNotEmpty));
    final recommendationStatus =
        (_homeDataStatus['recommendation_status'] ?? '').toString();

    List<String> evidenceKeys(String key) {
      final raw = _homeDataStatus[key];
      if (raw is! List) return const [];
      return raw.map((value) => value.toString()).toSet().toList();
    }

    String evidenceLabel(String key) {
      if (ml) {
        switch (key) {
          case 'price_forecast':
            return 'പരിശോധിച്ച വില പ്രവചനം';
          case 'yield_forecast':
            return 'പരിശോധിച്ച വിളവ് മാതൃക';
          case 'cost_coverage':
            return 'പൂർണ്ണ കൃഷിച്ചെലവ് വിവരങ്ങൾ';
          case 'soil_ph':
            return 'മണ്ണിന്റെ pH';
          case 'clay':
            return 'കളിമണ്ണിന്റെ അളവ്';
          case 'organic_carbon':
            return 'മണ്ണിലെ ജൈവ കാർബൺ';
          case 'temperature':
            return 'താപനില വിവരം';
          case 'moisture':
            return 'മണ്ണിലെ ഈർപ്പം';
          case 'rainfall':
            return 'മഴവിവരം';
          case 'area':
            return 'കൃഷിയിട വിസ്തീർണം';
          case 'location':
            return 'സ്ഥല വിവരം';
          case 'plot_selection':
            return 'ഒരു കൃഷിയിടം തിരഞ്ഞെടുക്കുക';
          default:
            return key.replaceAll('_', ' ');
        }
      }
      switch (key) {
        case 'price_forecast':
          return 'validated price forecast';
        case 'yield_forecast':
          return 'ML-validated yield model';
        case 'cost_coverage':
          return 'complete cultivation costs';
        case 'evidence_coverage':
          return 'sufficient evidence coverage';
        case 'financial_data':
          return 'complete financial inputs';
        case 'positive_net_return':
          return 'positive net return';
        case 'downside_scenario':
          return 'conservative return estimate';
        case 'soil_ph':
          return 'soil pH';
        case 'organic_carbon':
          return 'soil organic carbon';
        case 'temperature':
          return 'current temperature';
        case 'moisture':
          return 'soil moisture';
        case 'et0':
          return 'evapotranspiration';
        case 'rainfall':
          return 'rainfall';
        case 'budget_match':
          return 'a budget-compatible scenario';
        case 'location':
          return 'a resolved farm location';
        case 'area':
          return 'confirmed plot area';
        case 'plot_selection':
          return 'one selected plot';
        case 'sowing_window':
          return 'a supported planting window';
        case 'crop_match':
        case 'no_seasonal_candidate':
          return 'a crop matching the season and known conditions';
        case 'agmarknet':
          return 'a current local mandi observation';
        case 'diesel':
        case 'omc_source':
          return 'official same-day diesel data';
        case 'financial_validation':
        case 'no_financially_validated_candidate':
          return 'a crop passing all financial checks';
        default:
          return key.replaceAll('_', ' ');
      }
    }

    final financialGaps = evidenceKeys('financial_missing_evidence');
    final agronomicGaps = evidenceKeys('agronomic_missing_evidence');
    final contextGaps = evidenceKeys('blocking_missing_evidence');
    final reasonKeys = financialGaps.isNotEmpty
        ? financialGaps
        : agronomicGaps.isNotEmpty
            ? agronomicGaps
            : contextGaps.isNotEmpty
                ? contextGaps
                : evidenceKeys('missing_evidence');
    final reasonText = reasonKeys.map(evidenceLabel).join(', ');

    final statusText = _isHomeCropLoading
        ? (ml
            ? 'നിങ്ങളുടെ കൃഷിയിടം പരിശോധിക്കുന്നു…'
            : 'Checking your farm outlook…')
        : _networkFailed
            ? (_homeCropMessage ??
                (ml
                    ? 'ഇപ്പോൾ സെർവറുമായി ബന്ധപ്പെടാനായില്ല. വീണ്ടും ശ്രമിക്കാം.'
                    : 'Couldn’t reach the server right now. Tap refresh to try again.'))
            : _homeMeasuredPlot == null
                ? (ml
                    ? 'കൃത്യമായ ലാഭ കണക്കിനായി നിങ്ങളുടെ കൃഷിയിടത്തിന്റെ വിവരങ്ങൾ ചേർക്കുക.'
                    : 'Add your farm location and plot size to unlock profit estimates.')
                : recommendationStatus == 'CROP_IDEAS_ONLY'
                    ? (ml
                        ? 'സീസണിലെ സാധ്യതകൾ മാത്രം — ഇത് ലാഭ പ്രവചനമല്ല. ${reasonText.isEmpty ? 'ലാഭം കണക്കാക്കാൻ ആവശ്യമായ തെളിവുകൾ ഇതുവരെ ലഭ്യമല്ല.' : 'ഇനിയും പരിശോധിക്കേണ്ടത്: $reasonText.'}'
                        : 'Seasonal possibilities only—not a profit forecast. ${reasonText.isEmpty ? 'Evidence required for a profit estimate is still unavailable.' : 'Still to verify: $reasonText.'}')
                    : recommendationStatus == 'BUDGET_CONSTRAINED'
                        ? (ml
                            ? 'പരിശോധിച്ച കണക്ക് നൽകിയ ബജറ്റിനുള്ളിൽ പൊരുത്തപ്പെടുന്നില്ല അല്ലെങ്കിൽ നിക്ഷേപ തുക ലഭ്യമല്ല.'
                            : 'No verified scenario fits the entered budget, or its investment requirement is unavailable.')
                        : recommendationStatus == 'LOCATION_REQUIRED'
                            ? (ml
                                ? 'വിള വിവരം ലഭിക്കാൻ കൃഷിയിടത്തിന്റെ സ്ഥലം സ്ഥിരീകരിക്കുക.'
                                : 'Confirm the farm location before showing crop ideas.')
                            : recommendationStatus == 'NO_SEASONAL_CANDIDATE'
                                ? (ml
                                    ? 'നിലവിലെ സീസണും ലഭ്യമായ കൃഷി വിവരങ്ങളും പൊരുത്തപ്പെടുന്ന വിള കണ്ടെത്തിയില്ല.'
                                    : 'No catalog crop matched the current season and known conditions.')
                                : recommendationStatus ==
                                        'INSUFFICIENT_AGRONOMIC_EVIDENCE'
                                    ? (ml
                                        ? 'മണ്ണ് അല്ലെങ്കിൽ കാലാവസ്ഥാ വിവരങ്ങൾ അപൂർണ്ണമാണ്; വിളയുടെ പൊരുത്തം സ്ഥിരീകരിച്ചിട്ടില്ല.'
                                        : 'Soil or weather evidence is incomplete; crop suitability has not been confirmed.')
                                    : (ml
                                        ? 'ലാഭ പ്രവചനത്തിന് പ്രാദേശിക ചെലവും പരിശോധിച്ച വിലയും വിളവ് വിവരങ്ങളും ആവശ്യമാണ്.'
                                        : 'A profit estimate requires validated local price, yield, and cost evidence.');

    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Container(
        padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(
          gradient: const LinearGradient(
            colors: [Color(0xFF12251D), Color(0xFF1B4332)],
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
          ),
          borderRadius: BorderRadius.circular(24),
          boxShadow: [
            BoxShadow(
              color: const Color(0xFF12251D).withValues(alpha: 0.18),
              blurRadius: 16,
              offset: const Offset(0, 8),
            ),
          ],
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Flexible(
                  child: Container(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                    decoration: BoxDecoration(
                      color: Colors.white.withValues(alpha: 0.14),
                      borderRadius: BorderRadius.circular(20),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.spa_rounded,
                            size: 14, color: Color(0xFFCCF5E5)),
                        const SizedBox(width: 6),
                        Flexible(
                          child: Text(
                            ml ? 'കൃഷി വിവരങ്ങൾ' : 'FARM FORECAST',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              color: Color(0xFFCCF5E5),
                              fontSize: 11,
                              fontWeight: FontWeight.w700,
                              letterSpacing: 0.6,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                IconButton(
                  tooltip: ml
                      ? '\u0d2a\u0d41\u0d24\u0d41\u0d15\u0d4d\u0d15\u0d41\u0d15'
                      : 'Refresh crop suggestion',
                  style: IconButton.styleFrom(
                    backgroundColor: Colors.white.withValues(alpha: 0.12),
                  ),
                  icon: _isHomeCropLoading
                      ? const SizedBox.square(
                          dimension: 18,
                          child: CircularProgressIndicator(
                              strokeWidth: 2, color: Colors.white))
                      : const Icon(Icons.refresh_rounded, color: Colors.white),
                  onPressed: _isHomeCropLoading ? null : _loadHomeCropEstimate,
                ),
              ],
            ),
            const SizedBox(height: 10),
            Text(
              _planted == null
                  ? (ml ? 'വിള നിർദേശം' : 'Crop suggestion')
                  : (ml ? 'നട്ട വിള: $_planted' : 'Planted: $_planted'),
              style: const TextStyle(
                color: Colors.white,
                fontSize: 22,
                fontWeight: FontWeight.w800,
                letterSpacing: -0.2,
              ),
            ),
            const SizedBox(height: 10),
            if (hasOptions)
              Container(
                key: const Key('dashboard-crop-options'),
                decoration: BoxDecoration(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(16)),
                padding: const EdgeInsets.symmetric(horizontal: 12),
                child: options(),
              ),
            if (!hasOptions || _networkFailed || reasonText.isNotEmpty)
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.10),
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(
                    color: Colors.white.withValues(alpha: 0.14),
                  ),
                ),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(
                      _isHomeCropLoading
                          ? Icons.sync_rounded
                          : Icons.info_outline_rounded,
                      size: 18,
                      color: const Color(0xFFFFC107),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        hasOptions && _networkFailed && _homePlotId != null
                            ? (ml
                                ? 'പുതുക്കാനായില്ല. സൂക്ഷിച്ച വിവരങ്ങൾ കാണിക്കുന്നു.'
                                : 'Using your saved plot. Refresh to check live conditions.')
                            : statusText,
                        style: const TextStyle(
                          color: Color(0xFFEAF7F0),
                          fontSize: 13.5,
                          height: 1.38,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    style: OutlinedButton.styleFrom(
                      foregroundColor: Colors.white,
                      side: BorderSide(
                          color: Colors.white.withValues(alpha: 0.45)),
                      minimumSize: const Size(0, 42),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12),
                      ),
                    ),
                    onPressed: () => Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => AIAssistantScreen(
                          plantedCrop: _planted,
                        ),
                      ),
                    ),
                    icon: const Icon(Icons.auto_awesome_rounded, size: 17),
                    label: Text(
                      ml ? 'AI ഉപദേശം' : 'Ask AI',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: OutlinedButton.icon(
                    style: OutlinedButton.styleFrom(
                      foregroundColor: Colors.white,
                      side: BorderSide(
                          color: Colors.white.withValues(alpha: 0.45)),
                      minimumSize: const Size(0, 42),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12),
                      ),
                    ),
                    onPressed: () => setState(() => _market = true),
                    icon: const Icon(Icons.currency_rupee_rounded, size: 17),
                    label: Text(
                      ml ? 'വിലകൾ' : 'Prices',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                ),
              ],
            ),
            if (_homePrefsKey != null) ...[
              const SizedBox(height: 10),
              ElevatedButton.icon(
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFFFFC107),
                  foregroundColor: const Color(0xFF12251D),
                  minimumSize: const Size(double.infinity, 46),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(14),
                  ),
                  elevation: 0,
                ),
                onPressed: _choosePlanting,
                icon: const Icon(Icons.grass_rounded, size: 20),
                label: Text(
                  _homeIsSowed
                      ? (ml ? 'നട്ട വിള തിരുത്തുക' : 'Correct planted crop')
                      : (ml ? 'ഇതിനകം നട്ടു' : 'I already planted'),
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
              ),
            ],
          ],
        ),
      ),
      const SizedBox(height: 10),
      Container(
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: const Color(0xFFDCE9DF)),
        ),
        child: Material(
          type: MaterialType.transparency,
          borderRadius: BorderRadius.circular(18),
          clipBehavior: Clip.antiAlias,
          child: ExpansionTile(
              key: const PageStorageKey<String>('compare-farm-figures'),
              shape: const Border(),
              collapsedShape: const Border(),
              leading: Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(
                  color: const Color(0xFFE8F5E9),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: const Icon(Icons.calculate_outlined,
                    color: Color(0xFF1B5E20), size: 20),
              ),
              title: Text(
                ml ? 'സ്വന്തം കണക്ക്' : 'Compare your own figures',
                style: const TextStyle(
                  fontWeight: FontWeight.w700,
                  color: Color(0xFF12251D),
                ),
              ),
              children: [
                ManualIncomePlan(
                    key: ValueKey(_store?.owner),
                    ml: ml,
                    store: _store,
                    initialCrop: _manualCrop,
                    onRead: _read)
              ]),
        ),
      )
    ]);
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

class _SiriVoiceSheet extends StatelessWidget {
  final bool ml;
  final String screenName;
  final String? plantedCrop;
  final WidgetRef ref;

  final Widget? Function(String) guide;
  const _SiriVoiceSheet({
    required this.guide,
    required this.ml,
    required this.screenName,
    required this.plantedCrop,
    required this.ref,
  });

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<VoiceInteractionState>(
      valueListenable: VoiceNavigationService.stateNotifier,
      builder: (context, state, _) {
        return ValueListenableBuilder<String>(
          valueListenable: VoiceNavigationService.lastTranscriptNotifier,
          builder: (context, transcript, _) {
            return ValueListenableBuilder<String>(
              valueListenable: VoiceNavigationService.lastResponseNotifier,
              builder: (context, response, _) {
                return ValueListenableBuilder<String?>(
                  valueListenable: VoiceNavigationService.errorNotifier,
                  builder: (context, error, _) {
                    final isListening =
                        state == VoiceInteractionState.listening;
                    final isProcessing =
                        state == VoiceInteractionState.processing;
                    final isSpeaking = state == VoiceInteractionState.speaking;
                    final isFailed = state == VoiceInteractionState.failed;

                    final headline = isListening
                        ? (ml ? 'കേൾക്കുന്നു… പറയൂ' : 'Listening… Speak now')
                        : isProcessing
                            ? (ml ? 'മറുപടി തയ്യാറാക്കുന്നു…' : 'Thinking…')
                            : isSpeaking
                                ? (ml ? 'സംസാരിക്കുന്നു…' : 'Speaking…')
                                : isFailed
                                    ? (ml
                                        ? 'വ്യക്തമായില്ല, വീണ്ടും ശ്രമിക്കാം'
                                        : 'Didn’t catch that')
                                    : (ml
                                        ? 'എന്താണ് സഹായം വേണ്ടത്?'
                                        : 'How can I help?');

                    final orbColor = isListening
                        ? const Color(0xFF2E7D32)
                        : isProcessing
                            ? const Color(0xFFFFC107)
                            : isSpeaking
                                ? const Color(0xFF1E88E5)
                                : const Color(0xFF1F4E37);

                    return Container(
                      padding: EdgeInsets.fromLTRB(
                        20,
                        12,
                        20,
                        20 + MediaQuery.of(context).viewInsets.bottom,
                      ),
                      decoration: const BoxDecoration(
                        gradient: LinearGradient(
                          colors: [Color(0xFF102219), Color(0xFF1A3A2B)],
                          begin: Alignment.topCenter,
                          end: Alignment.bottomCenter,
                        ),
                        borderRadius:
                            BorderRadius.vertical(top: Radius.circular(28)),
                      ),
                      child: SafeArea(
                        top: false,
                        child: SingleChildScrollView(
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Container(
                                width: 40,
                                height: 4,
                                decoration: BoxDecoration(
                                  color: Colors.white.withValues(alpha: 0.25),
                                  borderRadius: BorderRadius.circular(4),
                                ),
                              ),
                              const SizedBox(height: 18),
                              GestureDetector(
                                onTap: () {
                                  if (isListening) {
                                    VoiceNavigationService.stopListening();
                                  } else if (isSpeaking) {
                                    VoiceNavigationService.stopSpeaking();
                                  } else if (!isProcessing) {
                                    VoiceNavigationService.startListening(
                                      guide: guide,
                                      context: context,
                                      ref: ref,
                                      currentScreenName: screenName,
                                      stayInOverlay: true,
                                    );
                                  }
                                },
                                child: AnimatedContainer(
                                  duration: const Duration(milliseconds: 250),
                                  width: isListening ? 82 : 72,
                                  height: isListening ? 82 : 72,
                                  decoration: BoxDecoration(
                                    shape: BoxShape.circle,
                                    color: orbColor,
                                    boxShadow: [
                                      BoxShadow(
                                        color: orbColor.withValues(alpha: 0.55),
                                        blurRadius: isListening ? 24 : 12,
                                        spreadRadius: isListening ? 4 : 1,
                                      ),
                                    ],
                                    border: Border.all(
                                      color:
                                          Colors.white.withValues(alpha: 0.35),
                                      width: 2,
                                    ),
                                  ),
                                  child: Icon(
                                    isListening
                                        ? Icons.mic_rounded
                                        : isProcessing
                                            ? Icons.auto_awesome_rounded
                                            : isSpeaking
                                                ? Icons.stop_rounded
                                                : Icons.mic_none_rounded,
                                    color: isProcessing
                                        ? const Color(0xFF12251D)
                                        : Colors.white,
                                    size: 34,
                                  ),
                                ),
                              ),
                              if (isListening)
                                const SizedBox(height: 32, child: MicMeter()),
                              const SizedBox(height: 14),
                              Text(
                                headline,
                                textAlign: TextAlign.center,
                                style: const TextStyle(
                                  color: Colors.white,
                                  fontSize: 18,
                                  fontWeight: FontWeight.w800,
                                ),
                              ),
                              if (transcript.isNotEmpty) ...[
                                const SizedBox(height: 12),
                                Container(
                                  width: double.infinity,
                                  padding: const EdgeInsets.symmetric(
                                      horizontal: 14, vertical: 10),
                                  decoration: BoxDecoration(
                                    color: Colors.white.withValues(alpha: 0.10),
                                    borderRadius: BorderRadius.circular(14),
                                  ),
                                  child: Text(
                                    '“$transcript”',
                                    textAlign: TextAlign.center,
                                    style: const TextStyle(
                                      color: Color(0xFFCCF5E5),
                                      fontSize: 14,
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                ),
                              ],
                              if (response.isNotEmpty) ...[
                                const SizedBox(height: 10),
                                Container(
                                  width: double.infinity,
                                  padding: const EdgeInsets.all(14),
                                  decoration: BoxDecoration(
                                    color: Colors.white,
                                    borderRadius: BorderRadius.circular(16),
                                  ),
                                  child: Text(
                                    response,
                                    style: const TextStyle(
                                      color: Color(0xFF12251D),
                                      fontSize: 14.5,
                                      height: 1.45,
                                    ),
                                  ),
                                ),
                              ] else if (error != null && error.isNotEmpty) ...[
                                const SizedBox(height: 10),
                                Text(
                                  error,
                                  textAlign: TextAlign.center,
                                  style: const TextStyle(
                                    color: Color(0xFFFFD54F),
                                    fontSize: 13,
                                  ),
                                ),
                              ],
                              const SizedBox(height: 14),
                              Wrap(
                                spacing: 8,
                                runSpacing: 8,
                                alignment: WrapAlignment.center,
                                children: [
                                  _voiceSuggestionChip(
                                    context,
                                    label: ml ? 'വിപണി' : 'Open market',
                                    command: VoiceCommand.openMarket,
                                  ),
                                  _voiceSuggestionChip(
                                    context,
                                    label: ml ? 'കാലാവസ്ഥ' : 'Weather',
                                    command: VoiceCommand.openWeather,
                                  ),
                                  _voiceSuggestionChip(
                                    context,
                                    label: ml ? 'കൃഷി മാപ്പ്' : 'Farm map',
                                    command: VoiceCommand.openFarmMap,
                                  ),
                                  _voiceSuggestionChip(
                                    context,
                                    label: ml ? 'വിള നിർദേശം' : 'Best crop?',
                                    command: VoiceCommand.askAdvisor,
                                    transcript: ml
                                        ? 'ഇപ്പോൾ എന്റെ കൃഷിയിടത്തിൽ ഏത് വിളയാണ് നല്ലത്?'
                                        : 'Which crop is best to grow on my farm now?',
                                  ),
                                ],
                              ),
                              const SizedBox(height: 16),
                              Row(
                                children: [
                                  Expanded(
                                    child: OutlinedButton.icon(
                                      style: OutlinedButton.styleFrom(
                                        foregroundColor: Colors.white,
                                        side: BorderSide(
                                          color: Colors.white
                                              .withValues(alpha: 0.35),
                                        ),
                                        minimumSize: const Size(0, 44),
                                        shape: RoundedRectangleBorder(
                                          borderRadius:
                                              BorderRadius.circular(14),
                                        ),
                                      ),
                                      onPressed: () {
                                        Navigator.pop(context);
                                        Navigator.push(
                                          context,
                                          MaterialPageRoute(
                                            builder: (_) => AIAssistantScreen(
                                              plantedCrop: plantedCrop,
                                              initialQuestion:
                                                  transcript.isNotEmpty
                                                      ? transcript
                                                      : null,
                                              initialAnswer: response.isNotEmpty
                                                  ? response
                                                  : null,
                                            ),
                                          ),
                                        );
                                      },
                                      icon: const Icon(
                                          Icons.keyboard_alt_outlined,
                                          size: 18),
                                      label: Text(
                                        ml ? 'ടൈപ്പ് ചെയ്യാം' : 'Type instead',
                                      ),
                                    ),
                                  ),
                                  const SizedBox(width: 10),
                                  Expanded(
                                    child: ElevatedButton.icon(
                                      style: ElevatedButton.styleFrom(
                                        backgroundColor:
                                            const Color(0xFFFFC107),
                                        foregroundColor:
                                            const Color(0xFF12251D),
                                        minimumSize: const Size(0, 44),
                                        shape: RoundedRectangleBorder(
                                          borderRadius:
                                              BorderRadius.circular(14),
                                        ),
                                        elevation: 0,
                                      ),
                                      onPressed: isProcessing
                                          ? null
                                          : () {
                                              if (isListening) {
                                                VoiceNavigationService
                                                    .stopListening();
                                              } else if (isSpeaking) {
                                                VoiceNavigationService
                                                    .stopSpeaking();
                                              } else {
                                                VoiceNavigationService
                                                    .startListening(
                                                  context: context,
                                                  ref: ref,
                                                  currentScreenName: screenName,
                                                  stayInOverlay: true,
                                                );
                                              }
                                            },
                                      icon: Icon(
                                        isListening || isSpeaking
                                            ? Icons.stop_rounded
                                            : Icons.mic_rounded,
                                        size: 18,
                                      ),
                                      label: Text(
                                        isListening || isSpeaking
                                            ? (ml ? 'നിർത്തുക' : 'Stop')
                                            : (ml ? 'വീണ്ടും ചോദിക്കൂ' : 'Ask'),
                                        style: const TextStyle(
                                            fontWeight: FontWeight.w800),
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            ],
                          ),
                        ),
                      ),
                    );
                  },
                );
              },
            );
          },
        );
      },
    );
  }

  Widget _voiceSuggestionChip(
    BuildContext context, {
    required String label,
    required VoiceCommand command,
    String? transcript,
  }) {
    return ActionChip(
      backgroundColor: Colors.white.withValues(alpha: 0.12),
      side: BorderSide(color: Colors.white.withValues(alpha: 0.2)),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
      label: Text(
        label,
        style: const TextStyle(
          color: Color(0xFFEAF7F0),
          fontSize: 12,
          fontWeight: FontWeight.w600,
        ),
      ),
      onPressed: () {
        if (transcript != null) {
          VoiceNavigationService.lastTranscriptNotifier.value = transcript;
        }
        VoiceNavigationService.executeCommand(
          context: context,
          command: command,
          transcript: transcript,
          ref: ref,
          currentScreenName: screenName,
          stayInOverlay: true,
        );
      },
    );
  }
}
