import '../utils/field_evidence.dart';
import '../utils/crop_mix.dart';
import '../utils/farm_income.dart';
import '../utils/extra_income.dart';
import '../services/federated_sales.dart';
import '../widgets/federated_panel.dart';
import '../widgets/extra_income_card.dart';
import '../utils/farm_tool.dart';
import '../widgets/farm_voice.dart';
import '../utils/crop_planning.dart';
import '../utils/crop_scenario.dart'
    show Quote, savedPlotQuotes, mergePlotQuotes;
import '../widgets/crop_options.dart';
import '../widgets/decision_evidence.dart';
import '../utils/decision_evidence_utils.dart';
import '../services/planting_cycle.dart';
import '../widgets/planting_picker.dart';
import 'ai_assistant_screen.dart';
import '../utils/soil_voice.dart';
import 'soil_health_screen.dart';
import 'dart:async';
import 'package:connectivity_plus/connectivity_plus.dart';
import '../services/farm_store.dart';
import '../services/farm_location.dart';
import '../widgets/teach_ai.dart';
import 'easy_farm.dart';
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
import '../services/edge_knowledge_service.dart';
import '../services/weather_service.dart';
import '../models/weather.dart';
import 'location_setup_screen.dart';
import 'farm_map_measurement_screen.dart';
import 'all_services_screen.dart';
import 'market_screen.dart';
import 'profile_screen.dart';
import 'weather_screen.dart';
import 'alerts_screen.dart';
import '../services/update_service.dart';
import '../services/tts_service.dart';
import '../services/voice_navigation_service.dart';
import '../services/token_service.dart';
import '../utils/plot_outlook.dart';
import '../utils/plot_dialogue.dart';
import '../services/farm_reference.dart';
import '../services/market_service.dart'
    show MarketService, MarketServiceException, MarketPrice, DistrictPriceCache;
import '../widgets/weather_alert_banner.dart';
import '../widgets/weather_video_banner.dart';

class DashboardScreen extends ConsumerStatefulWidget {
  const DashboardScreen({super.key});

  @override
  ConsumerState<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends ConsumerState<DashboardScreen> {
  final _optionsKey = GlobalKey<CropOptionsState>();
  String? _announcedAdvicePlot;
  int _adviceVersion = 0;

  String get _soilMessage => [
        SoilVoice.message(_homeDataStatus, context.l10n.isMalayalam,
            failed: _networkFailed),
        if (!_networkFailed) _optionsKey.currentState?.seasonalSummary ?? '',
      ].join(' ').trim();

  Future<String?> _checkSoil() async {
    final ml = context.l10n.isMalayalam;
    final key = _homePrefsKey;
    if (_refreshing) {
      return ml
          ? 'മണ്ണിന്റെ വിവരം പരിശോധിക്കുകയാണ്.'
          : 'I’m still checking your field.';
    }
    final version = _adviceVersion;
    await _loadHomeCropEstimate(remoteSoil: true);
    if (!mounted || _market || (key != null && key != _homePrefsKey)) {
      return null;
    }
    if (_homePlotId == null) {
      return ml ? 'ആദ്യം കൃഷിയിടം തിരഞ്ഞെടുക്കാം.' : 'Choose your field first.';
    }
    return SoilVoice.message(_homeDataStatus, ml,
        failed: _networkFailed || _adviceVersion == version);
  }

  String _priceForPlot(String crop, DateTime now, bool ml) {
    return priceOutlook(_homeDataStatus, crop, now, ml) ??
        SupportPrice.lookup(_place.state, marketCropQuery(crop), now)
            ?.speak(ml) ??
        (ml
            ? 'വില പ്രവചിക്കാൻ വിവരങ്ങൾ പോരാ.'
            : 'No verified price forecast yet.');
  }

  FederatedSales? get _sales {
    final profile = _plotProfile, store = _store;
    if (store == null || profile == null || _homePlotId == null) return null;
    final state = profile.state?.trim() ?? '',
        district = profile.district?.trim() ?? '';
    final place = _place;
    if (state.isEmpty ||
        district.isEmpty ||
        place.state.trim().toLowerCase() != state.toLowerCase() ||
        place.district.trim().toLowerCase() != district.toLowerCase()) {
      return null;
    }
    return FederatedSales(store, profile.farmerProfileId, state, district);
  }

  Future<void> _syncSales() async {
    final sales = _sales;
    if (!mounted ||
        sales == null ||
        !sales.enabled ||
        !await EdgeKnowledgeService.canSync()) {
      return;
    }
    final result = await sales.sync(DateTime.now());
    if (mounted &&
        (result == SyncResult.ready || result == SyncResult.submitted)) {
      setState(() {});
    }
  }

  List<ExtraIdea> _incomeIdeas(int id, String crop, bool ml) => extraIdeas(
      crop: crop,
      ml: ml,
      irrigation: _water(id),
      now: DateTime.now(),
      hasCattle: _plotProfile?.livestock.any((a) =>
              a.headCount > 0 &&
              const {'cow', 'cattle', 'buffalo', 'പശു', 'എരുമ'}
                  .contains(a.animalType.trim().toLowerCase())) ??
          false,
      round: _sales?.cached(DateTime.now()),
      records: (kind) => _store?.read(extraHistoryKey(id, kind)));

  Future<void> _recordExtra(int id, String crop, ExtraIdea idea,
      ExtraResult? outcome, bool ml) async {
    final store = _store;
    if (store == null || _homePlotId != id || _planted != crop) return;
    final sales = _sales;
    final key = extraHistoryKey(id, idea.kind);
    final history = ExtraHistory.read(store.read(key), DateTime.now());
    bool saved = false;
    try {
      saved = await store.save(key, history.update(outcome));
      if (saved && sales?.enabled == true) {
        saved =
            await sales!.record(id, idea.kind.name, outcome, DateTime.now());
      }
    } catch (_) {
      // A failed write should not be acknowledged as a confirmed outcome.
    }
    if (!mounted || _homePlotId != id || _planted != crop) return;
    setState(() {});
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(saved
            ? (ml ? 'ഈ ഫോണിൽ പുതുക്കി.' : 'Updated on this phone.')
            : (ml ? 'സൂക്ഷിക്കാനായില്ല.' : 'Could not save this result.'))));
  }

  String _growingSummary(String crop, bool ml) {
    final now = DateTime.now();
    final rain =
        plotRain(_weatherData, now, ml, cached: _weatherCached, planted: true);
    return [
      cropLabel(crop, ml),
      rain,
      sellingStep(crop, ml),
      if (_homePlotId != null)
        _incomeIdeas(_homePlotId!, crop, ml).firstOrNull?.action,
      incomeSteps(_plotProfile, crop, ml).values.firstOrNull,
      _priceForPlot(crop, now, ml)
    ].whereType<String>().join(' ');
  }

  void _announceAdvice(String key) {
    if (_announcedAdvicePlot == key) {
      return;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted ||
          !context.mounted ||
          _market ||
          _homePrefsKey != key ||
          _refreshing ||
          _waitingForWeather ||
          _reading != null ||
          TTSService.isMuted ||
          _networkFailed ||
          ModalRoute.of(context)?.isCurrent != true ||
          WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed ||
          VoiceNavigationService.currentState != VoiceInteractionState.idle ||
          _announcedAdvicePlot == key) {
        return;
      }
      final ml = context.l10n.isMalayalam;
      if (_planted != null) {
        _announcedAdvicePlot = key;
        _read(_growingSummary(_planted!, ml));
        return;
      }
      final choice = _optionsKey.currentState?.firstChoice ?? '';
      if (choice.isNotEmpty) {
        _announcedAdvicePlot = key;
        final summary = _optionsKey.currentState?.summaryForHome ?? '';
        if (summary.isNotEmpty) _read(summary);
        return;
      }
      if (!SoilVoice.missing(_homeDataStatus)) {
        return;
      }
      _announcedAdvicePlot = key;
      final crops = _optionsKey.currentState?.seasonalSummary ?? '';
      _read(ml
          ? '$crops മണ്ണിന്റെ ചില വിവരങ്ങൾ കിട്ടിയില്ല. ഒന്നും ടൈപ്പ് ചെയ്യേണ്ട. മൈക്ക് അമർത്തി മണ്ണ് പരിശോധിക്കൂ എന്ന് പറയാം.'
          : '$crops Some soil details are missing. No typing needed. Tap the microphone and say check my soil.');
    });
  }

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
    await TTSService.speak(message,
        language: context.l10n.isMalayalam ? 'ml' : null);
    if (mounted && _reading == message) setState(() => _reading = null);
  }

  bool _isWeatherLoading = false;
  // A saved forecast can stay visible while live weather changes crop order.
  // Wait for the current request before reading a choice aloud.
  bool _waitingForWeather = false;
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
      _retryFarm = null;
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
  final _updatedPlantings = <String, Plot>{};
  int? _chosenPlot;
  int? _editingWaterFor;
  SavedFarmProfile? _plotProfile;
  int _loadVersion = 0;
  Iterable<Plot> _plots(SavedFarmProfile profile) => profile.plots.where((p) =>
      p.id != null &&
      p.farmerConfirmed &&
      SavedFarmProfile.validCoordinates(p.latitude, p.longitude));
  Plot? _chosen(SavedFarmProfile profile) =>
      _plots(profile).where((p) => p.id == _chosenPlot).firstOrNull ??
      profile.primaryPlot;
  LocationState? _secondaryLocation;
  Future<LocationState> _locate(SavedFarmProfile profile, Plot plot) async {
    final primary = plot.id == profile.primaryPlot?.id;
    final located = primary
        ? profile
        : await resolveFarmProfile({
            'farmer_profile_id': profile.farmerProfileId,
            'plots': [plot.toJson()],
          }, secondary: true);
    return LocationState(
        state: located.state ?? '',
        district: located.district ?? '',
        latitude: plot.latitude!,
        longitude: plot.longitude!);
  }

  LocationState get _place {
    final profile = _plotProfile;
    if (profile == null) return AppState.activeFarm;
    final plot = _chosen(profile);
    if (plot != null && plot.id != profile.primaryPlot?.id) {
      final saved = _secondaryLocation;
      return saved?.latitude == plot.latitude &&
              saved?.longitude == plot.longitude
          ? saved!
          : LocationState(latitude: plot.latitude!, longitude: plot.longitude!);
    }
    return plot == null
        ? AppState.activeFarm
        : LocationState(
            state: profile.state ?? '',
            district: profile.district ?? '',
            latitude: plot.latitude!,
            longitude: plot.longitude!);
  }

  void _switchPlot(int? id) {
    if (id == null || id == _homePlotId || _savingPlanting) return;
    if (_reading != null) unawaited(_read(''));
    setState(() {
      _chosenPlot = id;
      _secondaryLocation = null;
      _mix = null;
      _weatherFarm = null;
      _weatherCached = false;
      _loadVersion++;
      _weatherRequest++;
      _waitingForWeather = false;
      _refreshing = false;
      _fetchingAdvice = false;
      _refreshPending = false;
      _homeMeasuredPlot = null;
      _homeKnowledgeBase = null;
      _homeDataStatus = {};
      _homePlotId = null;
      _weatherData = null;
      _savedAt = null;
      _announcedAdvicePlot = null;
      _restorePlanting(null, null);
    });
    unawaited(_loadHomeCropEstimate(known: _plotProfile));
  }

  Widget _plotPicker(bool ml) {
    final profile = _plotProfile;
    if (profile == null) return const SizedBox.shrink();
    final plots = _plots(profile).toList();
    if (plots.isEmpty) return const SizedBox.shrink();
    return Row(children: [
      IconButton(
          key: const Key('home-map-plot'),
          tooltip: ml ? 'പുതിയ കൃഷിയിടം അടയാളപ്പെടുത്തൂ' : 'Mark a new plot',
          onPressed: () => _openTool(FarmTool.map),
          icon: const Icon(Icons.add_location_alt_outlined)),
      const SizedBox(width: 10),
      Expanded(
          child: DropdownButton<int>(
              key: const Key('home-plot-picker'),
              isExpanded: true,
              value: _chosen(profile)?.id,
              items: [
                for (final p in plots)
                  DropdownMenuItem(
                      value: p.id,
                      child: Text(
                          p.plotName.trim().isEmpty
                              ? 'Plot ${p.id}'
                              : p.plotName,
                          overflow: TextOverflow.ellipsis))
              ],
              onChanged: _savingPlanting ? null : _switchPlot)),
      IconButton(
          tooltip: ml ? 'പുതുക്കൂ' : 'Refresh',
          onPressed: _refreshing ? null : () => _loadHomeCropEstimate(),
          icon: const Icon(Icons.refresh))
    ]);
  }

  Widget _decisionCard(bool ml, Widget Function() options) {
    final id = _homePlotId;
    final crop = _planted;
    final now = DateTime.now();
    final rain = plotRain(_weatherData, now, ml,
        cached: _weatherCached, planted: crop != null);
    if (id == null || _homeMeasuredPlot == null) {
      if (_refreshing || _isHomeCropLoading) {
        return const LinearProgressIndicator();
      }
      return TextButton.icon(
          onPressed: () => _openTool(FarmTool.map),
          icon: const Icon(Icons.map_outlined),
          label: Text(ml ? 'കൃഷിയിടം തിരഞ്ഞെടുക്കൂ' : 'Choose a plot'));
    }
    final sale = crop == null ? '' : sellingStep(crop, ml);
    final opportunities =
        crop == null ? const <ExtraIdea>[] : _incomeIdeas(id, crop, ml);
    final extras = crop == null
        ? <String>[]
        : incomeSteps(_plotProfile, crop, ml).values.toList();
    final price = crop == null ? '' : _priceForPlot(crop, now, ml);
    return Card(
        color: Colors.white,
        child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (_refreshing) const LinearProgressIndicator(),
                  if (_savedAt != null || _networkFailed)
                    Text(ml
                        ? 'സൂക്ഷിച്ച വിവരം • പുതുക്കൂ'
                        : 'Using your saved plot • refresh to check'),
                  if (crop != null) ...[
                    Text(
                        ml
                            ? 'നട്ട വിള • ${cropLabel(crop, ml)}'
                            : 'Growing $crop',
                        style: Theme.of(context).textTheme.titleLarge),
                    if (rain != null) Text(rain),
                    Text(sale, style: Theme.of(context).textTheme.titleMedium),
                    if (opportunities.isNotEmpty)
                      ExtraIncomeCard(
                          key: PageStorageKey('extras-$id-$crop'),
                          ideas: opportunities,
                          ml: ml,
                          listen: _read,
                          check: (kind) =>
                              _toggleVoice(discuss: true, extra: kind),
                          record: _store == null
                              ? null
                              : (idea, value) =>
                                  _recordExtra(id, crop, idea, value, ml)),
                    if (extras.isNotEmpty) ...[
                      const SizedBox(height: 8),
                      Text(extras.first, key: const Key('household-step')),
                      if (extras.length > 1)
                        ExpansionTile(
                            key: PageStorageKey('household-$id'),
                            tilePadding: EdgeInsets.zero,
                            title: Text(ml
                                ? 'കൂടുതൽ വരുമാനവഴികൾ'
                                : 'More ways to earn'),
                            children: [
                              for (final text in extras.skip(1))
                                ListTile(
                                    contentPadding: EdgeInsets.zero,
                                    title: Text(text),
                                    trailing: IconButton(
                                        icon: const Icon(Icons.volume_up),
                                        tooltip: ml ? 'കേൾക്കാം' : 'Listen',
                                        onPressed: () => _read(text)))
                            ])
                    ],
                    Text(price),
                    FilledButton.icon(
                        icon: const Icon(Icons.mic),
                        label: Text(
                            ml ? 'കേൾക്കാം, സംസാരിക്കാം' : 'Listen and talk'),
                        onPressed: () => _toggleVoice(discuss: true)),
                    TextButton.icon(
                        icon: const Icon(Icons.volume_up),
                        label: Text(ml ? 'കേൾക്കാം' : 'Listen'),
                        onPressed: () => _read(_growingSummary(crop, ml))),
                    OutlinedButton.icon(
                        icon: const Icon(Icons.storefront),
                        label: Text(ml ? 'വിപണി വില' : 'Check market prices'),
                        onPressed: () => Navigator.push(
                            context,
                            MaterialPageRoute(
                                builder: (_) => MarketScreen(
                                    initialCrop: crop,
                                    plotId: id,
                                    area: _homeMeasuredPlot?.areaAcres,
                                    fuel: _homeDataStatus['fuel'])))),
                    ExpansionTile(
                        key: PageStorageKey('next-$id'),
                        title: Text(ml ? 'അടുത്ത വിള' : 'Plan the next crop'),
                        children: [options()]),
                  ] else ...[
                    if (rain != null) Text(rain),
                    if (_refreshing &&
                        _water(id) == null &&
                        _homeDataStatus['telemetry'] == null &&
                        _homeDataStatus['byCrop'] == null)
                      Text(ml ? 'വിളകൾ പരിശോധിക്കുന്നു…' : 'Checking crops…')
                    else
                      options(),
                    if (_cropSowed == false ||
                        (_networkFailed && _homePrefsKey != null))
                      TextButton.icon(
                          onPressed: _savingPlanting ? null : _choosePlanting,
                          icon: const Icon(Icons.grass),
                          label: Text(ml ? 'വിള നട്ടോ?' : 'I already planted')),
                  ],
                ])));
  }

  Future<void> _restore() async {
    _store = await FarmStore.open();
    if (!mounted || _store == null) return;
    try {
      _network = Connectivity().onConnectivityChanged.listen((connections) {
        if (connections.any((c) => c != ConnectivityResult.none)) {
          unawaited(_syncEdgeKnowledgePack());
          if ((_networkFailed || _savedAt != null) && mounted && !_refreshing) {
            _loadHomeCropEstimate();
          }
        }
      }, onError: (_) {});
    } catch (_) {
      debugPrint('Could not watch farm connectivity');
    }
  }

  // Called only after the current profile has confirmed the plot and coordinates.
  void _restorePlot(SavedFarmProfile profile, Plot plot) {
    final store = _store;
    if (store == null || plot.id == null) return;
    final place = _place;
    final id = plot.id!;
    try {
      final weather = store.read('weather_$id');
      if (_weatherData == null &&
          weather != null &&
          weather['farmLat'] == plot.latitude &&
          weather['farmLng'] == plot.longitude) {
        _weatherData = WeatherData.fromJson(weather);
        _weatherFarm = place;
        _weatherCached = true;
      }
    } catch (_) {
      debugPrint('Could not read saved plot weather');
    }
    if (_homeDataStatus.containsKey('byCrop')) return;
    try {
      final snap = store.savedPlot(profile, plot,
          state: place.state,
          district: place.district,
          water: _water(id),
          now: DateTime.now());
      if (snap == null) return;
      final result = snap['result'] as Map<String, dynamic>;
      final loc = DetectedLocation(
          locality: place.district,
          district: place.district,
          state: place.state,
          formattedAddress: place.district);
      final area = plot.planningAcres!;
      final saved = DateTime.parse(snap['time']);
      final kb = _knowledgeBaseFromAutoRecommendation(result,
          areaAcres: area, location: loc, district: place.district);
      _homeDataStatus = {
        ...comparisonStatus(result),
        'snapshot_utc': saved.toUtc().toIso8601String(),
        'plot_soil': snap['plot_soil'],
        'irrigation': snap['irrigation'],
        'lab_ph': snap['lab_ph']
      };
      _homeKnowledgeBase = kb;
      _homeMeasuredPlot = MeasuredPlot(
          location: loc,
          areaAcres: area,
          lat: plot.latitude,
          lng: plot.longitude);
      _savedAt = saved.toLocal().toString().substring(0, 16);
    } catch (_) {
      debugPrint('Could not read saved plot comparison');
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

  void _refreshHarvest() {
    if (_refreshing) {
      _refreshPending = true;
    } else {
      unawaited(_loadHomeCropEstimate());
    }
  }

  Future<void> _teach(bool ml) async {
    final id = _homePlotId;
    if (id == null) return;
    final key = _homePrefsKey;
    var completed = false;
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
              completed = mounted && !_homeIsSowed;
            }));
    if (mounted &&
        message != null &&
        key == _homePrefsKey &&
        id == _homePlotId) {
      if (!completed) _refreshHarvest();
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }

  @override
  void initState() {
    super.initState();
    _resumeSales = AppLifecycleListener(onResume: () {
      if (mounted && _sales?.enabled == true) {
        setState(() {});
        unawaited(_syncSales());
      }
    });
    _priceUpdates = DistrictPriceCache.changes.listen((place) {
      if (mounted && place == (_place.state, _place.district)) {
        unawaited(_readPlotQuotes(place.$1, place.$2));
      }
    });
    VoiceNavigationService.errorNotifier.addListener(_showVoiceError);
    VoiceNavigationService.plantingRequest.addListener(_voicePlanting);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _checkLocationAndLoad();
      if (mounted) {
        UpdateService.checkForUpdate(context);
      }
    });
  }

  late final StreamSubscription<(String, String)> _priceUpdates;
  int _priceRevision = 0;
  String? _quoteDistrict;
  Map<String, Quote> _plotQuotes = const {};

  Future<void> _readPlotQuotes(String state, String district) async {
    final revision = ++_priceRevision;
    if (state != 'Kerala' || district.isEmpty) return;
    final saved = await DistrictPriceCache.read(state, district, '');
    if (!mounted ||
        revision != _priceRevision ||
        (_place.state, _place.district) != (state, district)) {
      return;
    }
    final quotes = savedPlotQuotes(saved, district, DateTime.now());
    setState(() {
      _quoteDistrict = district;
      _plotQuotes = quotes;
    });
  }

  void _preparePrices(String state, String district) {
    unawaited(_readPlotQuotes(state, district));
    unawaited(const MarketService().warmDistrict(state, district));
  }

  bool _syncing = false;
  EdgeKnowledgePack? _reference;
  Future<void> _syncEdgeKnowledgePack() async {
    if (!mounted || _syncing) return;
    _syncing = true;
    final service = EdgeKnowledgeService();
    final state = AppState.activeFarm.state.trim();
    try {
      Future<void> display() async {
        final pack = await service.loadLocalPack(state);
        if (mounted && state == AppState.activeFarm.state.trim()) {
          setState(() => _reference = pack);
        }
      }

      if (state.isNotEmpty) await display();
      if (!mounted || !await EdgeKnowledgeService.canSync()) return;
      final store = _store;
      unawaited(_syncSales());
      final updated = <int>{};
      await store?.flush(onAccepted: updated.add);
      if (mounted &&
          store?.owner == _store?.owner &&
          updated.contains(_homePlotId)) {
        _refreshHarvest();
      }
      if (!mounted || state.isEmpty || !await EdgeKnowledgeService.canSync()) {
        return;
      }
      if (await service.syncIfAllowed(state, fastNetworkAllowed: true) ==
          KnowledgeSyncStatus.updated) {
        await display();
      }
    } catch (_) {
      // Keep local data on transient failure.
    } finally {
      service.close();
      _syncing = false;
      if (mounted && state != AppState.activeFarm.state.trim()) {
        unawaited(_syncEdgeKnowledgePack());
      }
    }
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

  late final AppLifecycleListener _resumeSales;
  @override
  void dispose() {
    _resumeSales.dispose();
    _weatherRefresh?.cancel();
    _retryFarm?.cancel();
    _priceUpdates.cancel();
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
        _plotProfile = profile;
        _chosenPlot = _store?.selection(profile.farmerProfileId);
        final plot = _chosen(profile);
        if (plot != null && plot.id != null && _store != null) {
          final location = await _locate(profile, plot);
          if (!mounted ||
              _plotProfile != profile ||
              plot.id != _chosen(profile)?.id) {
            return;
          }
          _secondaryLocation = location;
          AppState.activeFarm = location;
          if (plot.farmerConfirmed) {
            _preparePrices(location.state, location.district);
          }
          setState(() {
            _homePlotId = plot.farmerConfirmed ? plot.id : null;
            _restorePlot(profile, plot);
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
              _homeDataStatus = {
                'plot_soil': plot.soilType,
                'irrigation': _water(_homePlotId),
              };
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

    unawaited(_fetchLiveWeather());
    _loadHomeCropEstimate();
    unawaited(_syncEdgeKnowledgePack());
  }

  bool? _water(int? id) => id == null
      ? null
      : confirmedWater(_store?.read('water_$id'), DateTime.now());
  bool _refreshPending = false;
  Future<void> _loadHomeCropEstimate(
      {bool remoteSoil = false, SavedFarmProfile? known}) async {
    if (!mounted || _refreshing) return;
    final ml = context.l10n.isMalayalam;
    _refreshing = true;
    final version = ++_loadVersion;
    final keepStatus = _networkFailed && _homeCropMessage != null;
    _networkFailed = false;
    setState(() {
      _isHomeCropLoading = _homeKnowledgeBase == null;
      if (!keepStatus) _homeCropMessage = null;
    });

    try {
      final profile =
          known ?? await ref.read(savedFarmProfileProvider.notifier).refresh();
      if (!mounted || version != _loadVersion) return;

      if (profile == null) {
        _plotProfile = null;
        _mix = null;
        _secondaryLocation = null;
        _chosenPlot = null;
        _homePlotId = null;
        _savedAt = null;
        _homeDataStatus = {};
        _restorePlanting(null, null);
        await _store?.forgetPlots();
        if (!mounted || version != _loadVersion) return;
        if (!_isWeatherLoading && _weatherData == null) _fetchLiveWeather();
        if (!mounted || version != _loadVersion) return;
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

      _plotProfile = profile;
      final plot = _chosen(profile);
      if (plot != null && plot.id != null) {
        final location = await _locate(profile, plot);
        if (!mounted || version != _loadVersion) return;
        _secondaryLocation = location;
        AppState.activeFarm = location;
        unawaited(_store?.select(profile.farmerProfileId, plot.id!));
      }
      final profileKey = plot == null
          ? null
          : 'agrykey_home_sowed_${profile.farmerProfileId}_${plot.id}';
      final planting =
          known == null ? plot : _updatedPlantings[profileKey] ?? plot;
      if (known == null) _updatedPlantings.remove(profileKey);
      final reported =
          planting?.currentCrop ?? planting?.cropsCurrentlyGrown.firstOrNull;
      final areaAcres =
          plot == null ? profile.totalAcreage : plot.planningAcres;
      if (_homePlotId != plot?.id ||
          _homePrefsKey != profileKey ||
          _homeDataStatus['plot_soil'] != plot?.soilType ||
          _homeDataStatus['irrigation'] != _water(plot?.id) ||
          _cropSowed != planting?.cropSowed ||
          (_cropSowed == true && reported != _planted) ||
          (_homeMeasuredPlot != null &&
              (_homeMeasuredPlot!.areaAcres != areaAcres ||
                  _homeMeasuredPlot!.lat != _place.latitude ||
                  _homeMeasuredPlot!.lng != _place.longitude ||
                  _homeMeasuredPlot!.location.state != _place.state ||
                  _homeMeasuredPlot!.location.district != _place.district))) {
        _mix = null;
        _weatherData = null;
        _weatherFarm = null;
        _weatherCached = false;
        _homeKnowledgeBase = null;
        _homeDataStatus = {};
        _activeHomeCrop = null;
        _homePlotId = null;
        _restorePlanting(null, null);
        _savedAt = null;
        if (plot != null && planting == plot) _restorePlot(profile, plot);
      }
      if (!mounted || version != _loadVersion) return;
      setState(
          () => _restorePlanting(profileKey, reported, planting?.cropSowed));
      _fetchLiveWeather();
      if (areaAcres == null || areaAcres <= 0) {
        if (!mounted || version != _loadVersion) return;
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

      final farm = _place;
      final district = farm.district;
      final state = farm.state;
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

      if (!mounted || version != _loadVersion) return;
      setState(() {
        _homeMeasuredPlot = measuredPlot;
        _homePlotId = plot?.farmerConfirmed == true ? plot?.id : null;
      });
      unawaited(_syncEdgeKnowledgePack());
      final pid = _homePlotId;
      // Prices must be available even if the separate crop forecast fails.
      if (pid != null && _store != null) {
        _preparePrices(state, district);
      }
      final water = _water(pid);
      if (pid != null) {
        _homeDataStatus = {
          ..._homeDataStatus,
          'plot_soil': plot?.soilType,
          'irrigation': water,
        };
      }
      if (pid != null) unawaited(_cacheCatalog(pid));
      Map<String, dynamic> result;
      final plantingRevision = _plantingRevision;
      _fetchingAdvice = true;
      try {
        result = await ref.read(decisionServiceProvider).autoRecommendCrops(
              backgroundRefresh: true,
              remoteSoil: remoteSoil,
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
              irrigationAvailable: water,
            );
      } catch (e) {
        debugPrint('Crop service unavailable');
        if (!mounted || version != _loadVersion) return;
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
          version != _loadVersion ||
          _homePrefsKey != profileKey ||
          _plantingRevision != plantingRevision) {
        return;
      }
      if (water != _water(pid)) return;
      final dataStatus = comparisonStatus(result);
      final lab = profile.latestSoilHealthCard;
      dataStatus['plot_soil'] = plot?.soilType;
      dataStatus['irrigation'] = water;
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
        await _store?.savePlot({
          'id': pid,
          'profileId': profile.farmerProfileId,
          'plot_soil': dataStatus['plot_soil'],
          'irrigation': dataStatus['irrigation'],
          'lab_ph': dataStatus['lab_ph'],
          'reported': reported,
          'cropSowed': planting?.cropSowed,
          'acres': areaAcres,
          'lat': latitude,
          'lng': longitude,
          'district': district,
          'state': state,
          'time': DateTime.now().toUtc().toIso8601String(),
          'result': {
            'data_collection_status': result['data_collection_status'],
            'recommendation_status': result['recommendation_status'],
            'comparison_risk_preference': result['comparison_risk_preference'],
            'geo_resolution_status': result['geo_resolution_status'],
            'seasonal_crop_ideas': result['seasonal_crop_ideas'],
            'crop_financial_gate_results':
                result['crop_financial_gate_results'],
            'stale_warnings': result['stale_warnings'],
            'recommended_alternatives': result['recommended_alternatives']
          }
        });
      }
      if (!mounted ||
          version != _loadVersion ||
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
        _restorePlanting(profileKey, reported, planting?.cropSowed);
        _homeDataStatus = dataStatus;
        _adviceVersion++;
        _homeCropMessage = knowledgeBase == null
            ? (ml
                ? 'വരുമാനം കണക്കാക്കാൻ വിവരങ്ങൾ പോരാ.'
                : 'More data is needed to estimate income.')
            : null;
        _isHomeCropLoading = false;
      });
      if (pid != null && profileKey != null) _announceAdvice(profileKey);
    } catch (e) {
      if (!mounted || version != _loadVersion) return;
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
      if (version == _loadVersion) {
        _refreshing = false;
        if (mounted && _refreshPending) {
          _refreshPending = false;
          unawaited(_loadHomeCropEstimate());
        }
        _fetchingAdvice = false;
        if (mounted) {
          setState(() => _isHomeCropLoading = false);
        }
      }
    }
  }

  Map? _mix;
  Future<void> _cacheCatalog(int id) async {
    try {
      final catalog = await ApiService.requestJson(
          method: 'GET', endpoint: '/api/v1/learning/status/$id');
      await _store?.save('catalog_$id', catalog);
      if (mounted && _homePlotId == id && catalog['planting'] is Map) {
        setState(() => _mix = catalog['planting']);
      }
    } catch (_) {}
  }

  FarmKnowledgeBase? _knowledgeBaseFromAutoRecommendation(
    Map<String, dynamic> result, {
    required double areaAcres,
    required DetectedLocation location,
    required String district,
  }) {
    final alternatives = comparisonStatus(result)['byCrop'] as Map? ?? const {};
    final crops = <CropIncomePrediction>[];
    final seen = <String>{};
    for (final item in alternatives.values.whereType<Map>()) {
      if (!seen.add(canonicalCrop(item['crop_id']))) continue;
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
          if (item['forecast_model'] != null &&
              item['yield_model_version'] != null &&
              item['conservative_return_inr'] is num)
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
        _updatedPlantings[key] = saved;
        _homeKnowledgeBase = null;
        _restorePlanting(key, saved.currentCrop, saved.cropSowed);
      });
      // A previous season's earnings cannot be relabelled as a new planting.
      _homeDataStatus = {
        'plot_soil': _homeDataStatus['plot_soil'],
        'irrigation': _water(id)
      };
      _savedAt = null;
      final owner = _plotProfile?.farmerProfileId;
      if (owner != null) await _store?.rememberPlanting(owner, saved);
      if (!mounted || key != _homePrefsKey) return;
      _announcedAdvicePlot = null;
      if (_refreshing) {
        _refreshPending = true;
      } else {
        unawaited(_loadHomeCropEstimate());
      }
    } catch (_) {
      if (!mounted || key != _homePrefsKey) return;
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('Could not save planting status. Please retry.')));
    } finally {
      if (mounted) setState(() => _savingPlanting = false);
    }
  }

  String _spokenPlotSummary() {
    final crop = _planted;
    if (crop != null) return _growingSummary(crop, context.l10n.isMalayalam);
    final options = _optionsKey.currentState;
    if (options?.suggestedCrop != null) return options!.summaryForHome;
    return SoilVoice.missing(_homeDataStatus)
        ? _soilMessage
        : options?.summaryForHome ?? '';
  }

  void _speakDashboardGreeting(WeatherData weather) {
    if (!mounted) return;
    final l10n = context.l10n;
    final loc = _weatherLocation ??
        "${AppState.activeFarm.district}, ${AppState.activeFarm.state}";
    if (!weather.isRecent(DateTime.now())) {
      _read([
        l10n.weatherUnavailable,
        _spokenPlotSummary(),
      ].join(' '));
      return;
    }
    final temp = "${weather.temperature.toStringAsFixed(1)}°C";
    final weatherAlert = resolveHighestWeatherAlert(
      _weatherData,
      ml: l10n.isMalayalam,
    );
    final now = DateTime.now();
    final next = weather.upcoming(now).firstOrNull;
    _read([
      l10n.dashboardVoiceGreeting(loc, temp),
      weatherCondition(weather.condition, l10n.isMalayalam),
      if (weatherAlert != null) weatherAlert.spokenText,
      _spokenPlotSummary(),
      if (next != null)
        '${weather.dayLabel(next, l10n.isMalayalam, now)}. ${next.rainSummary(l10n.isMalayalam)}',
      if (_activeHomeCrop != null) _activeHomeCrop!.cropNameLocal
    ].join('. '));
  }

  Future<void> _toggleVoice(
      {bool discuss = false, bool offline = false, ExtraKind? extra}) async {
    if (_reading != null) await _read('');
    if (!mounted || ModalRoute.of(context)?.isCurrent != true) return;
    final market = _market;
    final plotId = _homePlotId;
    final ml = context.l10n.isMalayalam;
    final dialogue = market || plotId == null
        ? null
        : PlotDialogue(
            () {
              final options = _optionsKey.currentState;
              final now = DateTime.now();
              final same = mounted && plotId == _homePlotId;
              final crop = _planted ?? options?.suggestedCrop;
              return (
                planted: same ? _planted : null,
                suggested: same ? options?.suggestedCrop : null,
                summary: !same
                    ? ''
                    : _planted == null
                        ? options?.summaryForHome ?? ''
                        : _growingSummary(_planted!, ml),
                reason: same ? options?.suggestedReason : null,
                rain: !same
                    ? null
                    : plotRain(_weatherData, now, ml,
                        cached: _weatherCached, planted: _planted != null),
                price: !same || crop == null
                    ? null
                    : priceOutlook(_homeDataStatus, crop, now, ml),
              );
            },
            ml,
            offer: (price) =>
                mounted && plotId == _homePlotId && _planted == null
                    ? _optionsKey.currentState?.checkOffer(price)
                    : null,
            costs: () => mounted && plotId == _homePlotId && _planted == null
                ? _optionsKey.currentState?.costAdvice
                : null,
            survey: (id) => mounted && plotId == _homePlotId && _planted == null
                ? _optionsKey.currentState?.surveyFor(id)
                : null,
            support: (crop) => mounted && plotId == _homePlotId
                ? SupportPrice.lookup(
                    _place.state, marketCropQuery(crop), DateTime.now())
                : null,
            canCheckOffer: () =>
                mounted &&
                plotId == _homePlotId &&
                _planted == null &&
                _optionsKey.currentState?.canCheckOffer == true,
            openingExtra: extra,
            extraIdeas: () =>
                mounted && _homePlotId == plotId && _planted != null
                    ? _incomeIdeas(plotId, _planted!, ml)
                    : const [],
            household: () =>
                mounted && _homePlotId == plotId && _planted != null
                    ? incomeSteps(_plotProfile, _planted!, ml)
                    : {},
            options: () {
              final options = mounted && plotId == _homePlotId
                  ? _optionsKey.currentState
                  : null;
              return (
                alternative: options?.alternative,
                profit: options?.profitAdvice
              );
            },
            dayRain: (offset) => mounted && plotId == _homePlotId
                ? plotRain(_weatherData, DateTime.now(), ml,
                    cached: _weatherCached,
                    planted: _planted != null,
                    dayOffset: offset)
                : null,
            savedQuote: (crop) async {
              if (!mounted || plotId != _homePlotId) return null;
              final location = _place;
              final commodity = marketCropQuery(crop);
              final saved = await DistrictPriceCache.read(
                  location.state, location.district, commodity);
              if (!mounted ||
                  plotId != _homePlotId ||
                  location.district != _place.district ||
                  location.state != _place.state) {
                return null;
              }
              return localMarketReply(saved, commodity, location.state,
                  location.district, ml, DateTime.now());
            },
            quote: (crop) async {
              if (!mounted || plotId != _homePlotId) return null;
              final location = _place;
              if (location.state.isEmpty || location.district.isEmpty) {
                return null;
              }
              final commodity = marketCropQuery(crop);
              final saved = DistrictPriceCache.read(
                  location.state, location.district, commodity);
              List<MarketPrice> quotes;
              try {
                quotes = await const MarketService()
                    .fetchMandiPrices(location.district, commodity,
                        state: location.state)
                    .timeout(const Duration(milliseconds: 3500));
              } on MarketServiceException {
                quotes = const [];
              } on TimeoutException {
                quotes = const [];
              }
              final records = [...quotes, ...await saved];
              if (!mounted ||
                  plotId != _homePlotId ||
                  location.district != _place.district ||
                  location.state != _place.state) {
                return null;
              }
              return localMarketReply(records, commodity, location.state,
                  location.district, ml, DateTime.now());
            });
    final planting = await Navigator.push<String>(
        context,
        MaterialPageRoute(
            builder: (_) => AIAssistantScreen(
                  voiceFirst: true,
                  startOffline: offline,
                  plotDialogue: dialogue,
                  startReview: discuss,
                  voiceLocation: _place,
                  onTool: _openTool,
                  onHarvest: _homePlotId == null
                      ? null
                      : () => _teach(context.l10n.isMalayalam),
                  plantedCrop: _planted,
                  fieldGuide: market
                      ? null
                      : () => _optionsKey.currentState?.conversationGuide(),
                  checkSoil: market ? null : _checkSoil,
                  fieldStatus: market ? null : () => _soilMessage,
                  screenSummary: () => market
                      ? _prices.currentState?.summary
                      : !mounted || plotId != _homePlotId
                          ? null
                          : _planted != null
                              ? _growingSummary(_planted!, ml)
                              : _optionsKey.currentState?.summaryForHome,
                )));
    if (mounted && planting != null && !market) await _choosePlanting(planting);
  }

  Future<void> _fetchLiveWeather() async {
    if (!mounted) return;
    final place = _place;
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
      _waitingForWeather = valid;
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
      _waitingForWeather = false;
      _isWeatherLoading = false;
    });
    if (_homePlotId != null &&
        _homePrefsKey != null &&
        !_isHomeCropLoading &&
        _homeDataStatus.isNotEmpty) {
      _announceAdvice(_homePrefsKey!);
    }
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
                child: Text(_market ? (ml ? 'വിലകൾ' : 'Prices') : 'Agry-Key',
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
          : Padding(
              padding: const EdgeInsets.fromLTRB(10, 0, 10, 38),
              child: Material(
                elevation: 12,
                color: Colors.white,
                borderRadius: BorderRadius.circular(20),
                child: ListTile(
                  title: Text(ml ? 'വായിക്കുന്നു…' : 'Reading…'),
                  subtitle: Text(_reading!,
                      maxLines: 1, overflow: TextOverflow.ellipsis),
                  trailing: IconButton(
                      icon: const Icon(Icons.close),
                      onPressed: () => _read('')),
                ),
              ),
            ),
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
                padding: const EdgeInsets.fromLTRB(14, 12, 14, 96),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    _plotPicker(ml),
                    if (_homePlotId != null &&
                        _homePrefsKey != null &&
                        _cropSowed == null &&
                        !_homeIsSowed &&
                        !_networkFailed)
                      SizedBox(
                        width: double.infinity,
                        child: Card(
                          key: const Key('plot_crop_status_prompt_card'),
                          child: Padding(
                            padding: const EdgeInsets.all(14),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                Text(
                                  ml
                                      ? 'ഈ സ്ഥലത്ത് വിള നട്ടിട്ടുണ്ടോ?'
                                      : 'Have you planted this plot?',
                                  style: const TextStyle(
                                      fontWeight: FontWeight.w700,
                                      fontSize: 15),
                                ),
                                const SizedBox(height: 10),
                                Row(children: [
                                  Expanded(
                                    child: OutlinedButton.icon(
                                        key: const Key('plot_not_grown_btn'),
                                        onPressed: _savingPlanting ||
                                                (_refreshing &&
                                                    !_fetchingAdvice)
                                            ? null
                                            : () => _savePlanting(
                                                _homePrefsKey!, null),
                                        icon: const Icon(Icons.close_rounded,
                                            size: 18),
                                        label: Text(ml ? 'ഇല്ല' : 'Not yet')),
                                  ),
                                  const SizedBox(width: 10),
                                  Expanded(
                                    child: FilledButton.icon(
                                        key:
                                            const Key('plot_already_grown_btn'),
                                        onPressed: _savingPlanting ||
                                                (_refreshing &&
                                                    !_fetchingAdvice)
                                            ? null
                                            : _choosePlanting,
                                        icon: const Icon(Icons.spa_rounded,
                                            size: 18),
                                        label: Text(
                                            ml ? 'നട്ടു' : 'Yes, select crop')),
                                  ),
                                ]),
                              ],
                            ),
                          ),
                        ),
                      ),
                    _buildHomeIncomeSection(languageCode),
                    SizedBox(
                      width: double.infinity,
                      child: OutlinedButton.icon(
                        key: const Key('home-farm-tools'),
                        icon: const Icon(Icons.agriculture_outlined),
                        label: Text(ml ? 'വിളയും വരുമാനവും താരതമ്യം ചെയ്യാം' : 'Compare crops and income'),
                        onPressed: () {
                          if (_reading != null) _read('');
                          final place = _place;
                          Navigator.push(context, MaterialPageRoute(
                            builder: (_) => EasyFarm.fromPlot(
                              plotDistrict: place.state.trim().toLowerCase() == 'kerala'
                                  ? place.district.trim() : '',
                              plotAcres: _homeMeasuredPlot?.areaAcres,
                            ),
                          ));
                        },
                      ),
                    ),
                    const SizedBox(height: 2),

                    if (_homePlotId == null || _homeMeasuredPlot == null)
                      FarmInvitation(ml: ml, onTap: _toggleVoice),
                    Wrap(spacing: 8, children: [
                      OutlinedButton.icon(
                          key: const Key('home-daily-report'),
                          icon: const Icon(Icons.storefront_outlined),
                          label: Text(ml ? 'വിപണി വില' : 'Daily prices'),
                          onPressed: () {
                            if (_reading != null) _read('');
                            setState(() => _market = true);
                          }),
                      OutlinedButton.icon(
                          key: const Key('home-offline-voice'),
                          icon: const Icon(Icons.cloud_off_outlined),
                          label: Text(ml ? 'ഓഫ്‌ലൈൻ സംഭാഷണം' : 'Talk offline'),
                          onPressed: () =>
                              _toggleVoice(offline: true, discuss: true)),
                    ]),
                    const SizedBox(height: 12),
                    FarmTiles([
                      FarmTool.map,
                      FarmTool.crops,
                      FarmTool.profit,
                    ], open: _openTool),
                    ExpansionTile(
                      key: const PageStorageKey('farm-tools'),
                      tilePadding: const EdgeInsets.symmetric(horizontal: 8),
                      leading: const Icon(Icons.apps_rounded),
                      title: Text(ml ? 'ഉൽപ്പന്നങ്ങൾ, ഓർഡറുകൾ, സേവനങ്ങൾ' : 'Products, orders and services'),
                      children: [FarmTiles([
                      FarmTool.products,
                      FarmTool.orders,
                      FarmTool.services
                    ], open: _openTool)]),
                    const SizedBox(height: 14),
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
                                            'Open\u2011Meteo',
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

                    if (_homePlotId != null)
                      Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: OutlinedButton.icon(
                              onPressed: () => _teach(ml),
                              icon: const Icon(Icons.scale_outlined),
                              label: Text(ml
                                  ? 'വിളവ് രേഖപ്പെടുത്തുക'
                                  : 'Record harvest'))),

                    if (_sales case final sales?)
                      FederatedPanel(
                          key: PageStorageKey(
                              'district-${sales.profile}-$_homePlotId-$_planted'),
                          sales: sales,
                          plot: _homePlotId!,
                          ml: ml,
                          product: _planted == null
                              ? null
                              : canonicalCrop(_planted!),
                          label: _planted == null
                              ? null
                              : cropLabel(_planted!, ml),
                          listen: _read,
                          refresh: () {
                            if (mounted) setState(() {});
                            unawaited(_syncSales());
                          }),
                    if (_reference != null &&
                        _reference!.state == AppState.activeFarm.state.trim() &&
                        _reference!.cropProfiles.isNotEmpty)
                      ExpansionTile(
                          key: PageStorageKey('calendar'),
                          title: Text(ml ? 'നടീൽ കലണ്ടർ' : 'Planting calendar'),
                          children: [
                            Text(_reference!.generatedAt.split('T').first),
                            for (final crop in _reference!.cropProfiles)
                              ListTile(
                                  title: Text(crop['name_en'].toString()),
                                  subtitle: Text(
                                      (crop['season_window'] as List? ?? [])
                                          .join(', ')))
                          ]),
                    ExpansionTile(
                        key: const PageStorageKey<String>(
                            "dashboard-source-details"),
                        title: Text(ml
                            ? 'വിവരങ്ങളുടെ ഉറവിടവും പരിമിതികളും'
                            : 'Sources and limitations'),
                        children: [
                          DecisionEvidence(
                            malayalam: ml,
                            status: _homeDataStatus,
                            price: _homeDataStatus['byCrop']
                                    ?[_activeHomeCrop?.cropId] ??
                                const {},
                          )
                        ]),
                    if (_homeIsSowed && _homePrefsKey != null)
                      TextButton.icon(
                          onPressed: () => _finishCycle(ml),
                          icon: const Icon(Icons.check_circle_outline),
                          label: Text(ml
                              ? 'വിളവെടുപ്പ് പൂർത്തിയായി'
                              : 'Finish cycle without recording yield')),
                  ],
                ),
              ),
            ),
      bottomNavigationBar: SafeArea(
        top: false,
        child: SizedBox(
          // Keep the whole mic inside the navigation hit area and clear of plot actions.
          height: 96,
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
                        final summary = _spokenPlotSummary();
                        _read(summary.isEmpty
                            ? l10n.weatherUnavailable
                            : summary);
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
                      label: languageCode == 'ml' ? 'മൈക്ക്' : 'Voice',
                    ),
                    BottomNavigationBarItem(
                      icon: const Icon(Icons.volume_up_rounded),
                      label: languageCode == 'ml' ? 'കേൾ' : 'Listen',
                    ),
                    BottomNavigationBarItem(
                      icon: const Icon(Icons.person),
                      label: l10n.dashboardNavProfile,
                    ),
                  ],
                ),
              ),
              Positioned(
                top: 0,
                child: ValueListenableBuilder<VoiceInteractionState>(
                    valueListenable: VoiceNavigationService.stateNotifier,
                    builder: (_, voice, child) {
                      final active = voice == VoiceInteractionState.speaking ||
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
        _weatherData!.isRecent(DateTime.now()) &&
        DateTime.now().difference(weatherAt) < const Duration(hours: 2);
    final planning = plot == null
        ? _homeDataStatus
        : planningStatus(_homeDataStatus,
            state: plot.location.state,
            acres: plot.areaAcres,
            month: now.month,
            temperature: recent ? _weatherData?.temperature : null);
    if (plot != null) {
      addDistrictReference(planning, plot.location.district, _homePlotId);
      if (_homePlotId != null && _quoteDistrict == plot.location.district) {
        mergePlotQuotes(planning, plot.location.district, _plotQuotes);
      }
    }
    if (plot != null &&
        recent &&
        (!_weatherCached || planning['calendar_only'] == true) &&
        _weatherData != null) {
      final data = planning['telemetry'] as Map;
      final daily = _weatherData!.upcoming(DateTime.now());
      final outlook =
          Map<String, dynamic>.from(data['crop_outlook'] as Map? ?? const {});
      for (final id in (data['seasonal_candidates'] as List? ?? const [])
          .whereType<String>()) {
        final previous = outlook[id] as Map? ?? const {};
        if (previous['as_of'] == now.toIso8601String().split('T').first &&
            previous['district'] == plot.location.district &&
            (previous['forecast_days'] ?? 0) > 0) {
          continue;
        }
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
    final farmProfile = ref.watch(savedFarmProfileProvider).asData?.value;
    final weights = localMix(farmProfile?.plots ?? const []);
    final mal = languageCode == 'ml';
    final id = _homePlotId;
    final water = _water(id);
    // Use the same plot-scoped answer shown by the controls, including when
    // the profile refresh failed or the saved answer just expired.
    if (plot != null && id != null) {
      planning['irrigation'] = water;
      final lab = _plotProfile?.latestSoilHealthCard;
      final issued = lab?.issueDate;
      if (lab?.plotId == id &&
          issued != null &&
          !issued.isAfter(DateTime.now()) &&
          DateTime.now().difference(issued).inDays <= 365 &&
          lab?.phLevel != null) {
        planning['lab_ph'] = lab!.phLevel;
      }
    }
    final note = plot == null
        ? ''
        : surveyNote(plot.location.state, plot.location.district, mal);
    final question = mal
        ? 'മഴയില്ലെങ്കിൽ നനയ്ക്കാനാകുമോ?'
        : 'Can you irrigate during dry spells?';
    final soil = planning['telemetry'];
    final screening =
        soil is Map ? soil['screening_soil'] ?? soil['soilgrids'] : null;
    final ph =
        planning['lab_ph'] ?? (screening is Map ? screening['ph_level'] : null);
    final soilMessage = ph is num && ph.isFinite && ph > 0 && ph <= 14
        ? (planning['lab_ph'] != null
            ? (mal ? 'പരിശോധിച്ച പി എച്ച് $ph' : 'Tested pH $ph')
            : (mal
                ? 'ഏകദേശ പി എച്ച് $ph. മണ്ണ് പരിശോധിച്ച് ഉറപ്പാക്കൂ.'
                : 'Estimated pH $ph. Confirm with a soil test.'))
        : (mal
            ? 'ഈ സ്ഥലത്തെ പി എച്ച് ലഭ്യമല്ല. കൃഷിഭവനിൽ മണ്ണ് പരിശോധിക്കൂ.'
            : 'Plot pH unavailable. Ask the local agriculture office for a soil test.');
    Future<void> answer(bool? value) async {
      final store = _store;
      if (store == null || id == null) return;
      // A previous choice may still be playing as the farmer changes
      // the water answer. Stop it before a new crop appears.
      if (_reading != null) await _read('');
      if (!mounted || _homePlotId != id) return;
      final ok = await store.save('water_$id',
          {'at': DateTime.now().toUtc().toIso8601String(), 'water': value});
      if (!mounted || _homePlotId != id) return;
      if (!ok) {
        _read(mal ? 'വീണ്ടും ശ്രമിക്കുക' : 'Could not save. Try again.');
        return;
      }
      setState(() {
        _editingWaterFor = null;
        if (value != water) _announcedAdvicePlot = null;
        _homeDataStatus = {
          ..._homeDataStatus,
          'irrigation': value,
          'byCrop': {}
        };
        _homeKnowledgeBase = null;
      });
      if (_refreshing) {
        _refreshPending = true;
      } else {
        await _loadHomeCropEstimate();
      }
    }

    final needsSoilHelp = id != null && SoilVoice.missing(_homeDataStatus);
    List<Widget> soilActions(bool ml) => [
          Wrap(spacing: 12, runSpacing: 8, children: [
            FilledButton.tonalIcon(
              key: const Key('hear-soil-help'),
              style: FilledButton.styleFrom(minimumSize: const Size(110, 60)),
              icon: Icon(_reading == null ? Icons.volume_up : Icons.stop_circle,
                  size: 32),
              label: Text(_reading == null
                  ? (ml ? 'കേൾക്കാം' : 'Listen')
                  : (ml ? 'നിർത്തുക' : 'Stop')),
              onPressed: () => _read(_soilMessage),
            ),
            FilledButton.tonalIcon(
              key: const Key('check-soil-again'),
              style: FilledButton.styleFrom(minimumSize: const Size(110, 60)),
              icon: const Icon(Icons.refresh, size: 32),
              label: Text(ml ? 'വീണ്ടും നോക്കാം' : 'Check again'),
              onPressed: _isHomeCropLoading
                  ? null
                  : () async {
                      if (_reading != null) await _read('');
                      if (!mounted) return;
                      final message = await _checkSoil();
                      if (mounted &&
                          context.mounted &&
                          message != null &&
                          ModalRoute.of(context)?.isCurrent == true &&
                          !TTSService.isMuted) {
                        await _read(message);
                      }
                    },
            ),
          ]),
          TextButton.icon(
            key: const Key('soil-help-details'),
            icon: const Icon(Icons.support_agent),
            label: Text(ml
                ? 'സഹായിയോടൊപ്പം മണ്ണ് വിവരം നോക്കാം'
                : 'Review soil details with a helper'),
            onPressed: () async {
              if (_reading != null) await _read('');
              if (!mounted || !context.mounted) return;
              await Navigator.of(context).push(MaterialPageRoute(
                  builder: (_) =>
                      SoilHealthScreen(initialPlotId: _homePlotId)));
              if (mounted) await _loadHomeCropEstimate();
            },
          ),
        ];
    Widget options() => Column(children: [
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 12),
            child: CropOptions(
              key: _optionsKey,
              saleRound: _sales?.cached(DateTime.now()),
              compact: true,
              onListen: _read,
              onDiscuss: () => _toggleVoice(discuss: true),
              onMarket: (name) => Navigator.push(
                  context,
                  MaterialPageRoute(
                      builder: (_) => MarketScreen(
                          initialCrop: name,
                          plotId: _homePlotId,
                          area: plot?.areaAcres,
                          fuel: _homeDataStatus['fuel']))),
              status: {
                ...planning,
                'planting':
                    _mix ?? _store?.read('catalog_$_homePlotId')?['planting'],
                'plot_state': plot?.location.state,
                if (_savedAt != null) 'checked_on': _savedAt,
                'plot_id': _homePlotId,
                'plot_district': plot?.location.district,
                if (recent &&
                    (!_weatherCached || planning['snapshot_utc'] != null))
                  'recent_temperature': _weatherData?.temperature
              },
              current: _planted,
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
          ),
          if (id != null && plot != null && _store != null)
            Card(
                color: Colors.white,
                child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          if (water != null && _editingWaterFor != id)
                            TextButton.icon(
                              key: const Key('edit-irrigation'),
                              icon: const Icon(Icons.edit_outlined),
                              onPressed: () =>
                                  setState(() => _editingWaterFor = id),
                              label: Text(water
                                  ? (mal
                                      ? 'നനയ്ക്കാം • മാറ്റാം'
                                      : 'Can irrigate • Change')
                                  : (mal
                                      ? 'നനയ്ക്കാൻ കഴിയില്ല • മാറ്റാം'
                                      : 'No irrigation • Change')),
                            )
                          else ...[
                            Row(children: [
                              Expanded(
                                  child: Text(question,
                                      style: Theme.of(context)
                                          .textTheme
                                          .titleMedium)),
                              IconButton(
                                  tooltip: mal ? 'കേൾക്കാം' : 'Listen',
                                  icon: const Icon(Icons.volume_up),
                                  onPressed: () => _read(question))
                            ]),
                            Wrap(spacing: 8, children: [
                              for (final v in <bool?>[true, false, null])
                                ChoiceChip(
                                    avatar: Icon(
                                        v == true
                                            ? Icons.water_drop
                                            : v == false
                                                ? Icons.water_drop_outlined
                                                : Icons.help_outline,
                                        size: 18),
                                    label: Text(v == true
                                        ? (mal ? 'കഴിയും' : 'Yes')
                                        : v == false
                                            ? (mal ? 'കഴിയില്ല' : 'No')
                                            : (mal ? 'അറിയില്ല' : 'Unsure')),
                                    selected: v == water,
                                    onSelected: (_) => answer(v))
                            ]),
                          ],
                          ExpansionTile(
                              key: PageStorageKey('soil-$id'),
                              tilePadding: EdgeInsets.zero,
                              title: Text(
                                  mal ? 'മണ്ണിന്റെ വിവരം' : 'Soil details'),
                              children: [
                                Text(soilMessage),
                                if (needsSoilHelp) ...soilActions(mal),
                                IconButton(
                                    icon: const Icon(Icons.volume_up),
                                    onPressed: () =>
                                        _read('$soilMessage $note')),
                                if (note.isNotEmpty) ...[
                                  Text(note),
                                  const Text(
                                      'Kerala Soil Fertility • Kerala DES 2024–25, Table 13')
                                ]
                              ]),
                        ]))),
          if (needsSoilHelp && _store == null) ...soilActions(mal),
          if (weights.isNotEmpty &&
              farmProfile?.district == plot?.location.district &&
              farmProfile?.state == plot?.location.state)
            TextButton.icon(
                icon: const Icon(Icons.share),
                label: Text(mal
                    ? 'വിളകളുടെ പങ്ക് പങ്കിടാം'
                    : 'Share planting percentages'),
                onPressed: () async {
                  final message = mal
                      ? 'ജില്ലയിലെ കണക്കിന് ഈ മാസത്തെ വിളകളുടെ ശതമാനം അക്കൗണ്ടുമായി ബന്ധപ്പെടുത്തി സെർവറിൽ സൂക്ഷിക്കും. വിസ്തീർണം അയയ്ക്കില്ല. പങ്കിടണോ?'
                      : 'Store this month’s crop percentages linked to your account on the server for district comparisons? No acreage is sent.';
                  final ok = await showDialog<bool>(
                      context: context,
                      builder: (ctx) => AlertDialog(
                              content: Column(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    Text(message),
                                    IconButton(
                                        onPressed: () => _read(message),
                                        icon: const Icon(Icons.volume_up))
                                  ]),
                              actions: [
                                TextButton(
                                    onPressed: () => Navigator.pop(ctx, false),
                                    child: Text(mal ? 'വേണ്ട' : 'Cancel')),
                                FilledButton(
                                    onPressed: () => Navigator.pop(ctx, true),
                                    child: Text(mal ? 'പങ്കിടാം' : 'Share'))
                              ]));
                  if (!mounted ||
                      ok != true ||
                      ref.read(savedFarmProfileProvider).asData?.value !=
                          farmProfile) {
                    return;
                  }
                  try {
                    final model = await ApiService.requestJson(
                        method: 'POST',
                        endpoint: '/api/v1/learning/planting-model',
                        body: {'consent': true, 'weights': weights});
                    if (!mounted || id != _homePlotId) return;
                    setState(() => _mix = model);
                    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
                        content: Text(mal
                            ? 'പങ്കിട്ടു'
                            : 'Planting percentages shared')));
                  } catch (_) {
                    if (mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
                          content: Text(mal
                              ? 'വീണ്ടും ശ്രമിക്കുക'
                              : 'Could not confirm sharing. Try again.')));
                    }
                  }
                })
        ]);
    return _decisionCard(mal, options);
  }

  Future<void> _openTool(FarmTool tool) async {
    if (!mounted) return;
    if (_reading != null) await _read('');
    if (!mounted) return;
    final ml = context.l10n.isMalayalam;
    final result = await Navigator.push<Object?>(
        context,
        MaterialPageRoute(
            builder: (_) => farmDestination(tool,
                planted: _planted,
                plotId: _homePlotId,
                harvest: _homePlotId == null ? null : () => _teach(ml))));
    if (mounted &&
        (tool == FarmTool.services ||
            result is FarmMapMeasurementResult && result.savedToBackend)) {
      await _loadHomeCropEstimate();
    }
  }
}
