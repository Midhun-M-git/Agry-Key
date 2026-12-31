import '../services/tts_service.dart';
import '../services/farm_reference.dart';
import 'package:url_launcher/url_launcher.dart';
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/app_state.dart';
import '../l10n/app_localizations.dart';
import '../services/edge_knowledge_service.dart';
import '../services/market_service.dart';
import '../services/farm_location.dart';
import '../services/api_service.dart';
import '../widgets/voice_text_field.dart';
import 'ai_assistant_screen.dart';
import '../widgets/market_trip_card.dart';

import '../utils/market_query.dart';
import '../widgets/market_directory.dart';
export '../utils/market_query.dart' show marketCropQuery;

class MarketScreen extends ConsumerStatefulWidget {
  final ReportingDistrict? report;
  final String initialCrop;
  final bool embedded;
  final dynamic fuel;
  final double? area;
  final int? plotId;
  const MarketScreen(
      {super.key,
      this.report,
      this.initialCrop = '',
      this.embedded = false,
      this.fuel,
      this.area,
      this.plotId});

  @override
  ConsumerState<MarketScreen> createState() => MarketScreenState();
}

class MarketScreenState extends ConsumerState<MarketScreen> {
  final TextEditingController searchController = TextEditingController();
  final MarketService marketService = const MarketService();

  List<MarketPrice> prices = const [];
  bool isLoading = true;
  int _visible = 20;
  String? _packDate;
  SupportPrice? _support;
  FarmHistory? _history;

  Future<void> _readHistory(
      String state, String district, String crop, int request) async {
    for (final refresh in [false, true]) {
      final row =
          await FarmHistory.load(state, district, crop, refresh: refresh);
      if (!mounted ||
          request != _request ||
          _district != district ||
          _loadedFarm != _farm) {
        return;
      }
      if (row != null) setState(() => _history = row);
    }
  }

  String _referenceSpeech(bool ml) => [
        if (prices.isEmpty && !isLoading)
          ml
              ? 'ഇന്നത്തെ പ്രാദേശിക വില ഉറപ്പിക്കാനായില്ല.'
              : 'No verified local quote today.',
        if (_support != null) _support!.speak(ml),
        if (_history != null) _history!.describe(ml),
      ].join(' ');

  bool get _hasReference => _support != null || _history != null;
  String? errorMessage;
  Map? _regional;
  int _fuelRequest = 0;
  (String, String) get _farm =>
      (AppState.activeFarm.state, AppState.activeFarm.district);
  late (String, String) _loadedFarm;
  Map get rates {
    final data =
        _regional ?? (widget.fuel is Map ? widget.fuel as Map : const {});
    final today = MarketPrice.indiaTime(DateTime.now())
        .toIso8601String()
        .split('T')
        .first;
    if (_loadedFarm != _farm ||
        data['effective_date'] != today ||
        (data['status'] != null && data['status'] != 'AVAILABLE')) {
      return const {};
    }
    return data;
  }

  Future<void> _loadFuel() async {
    final generation = ++_fuelRequest;
    final farm = _farm;
    if (!widget.embedded || AppState.activeFarm.district.isEmpty) return;
    final query = Uri(queryParameters: {
      'district': AppState.activeFarm.district,
      'state': AppState.activeFarm.state
    }).query;
    try {
      final result = await ApiService.requestJson(
          method: 'GET', endpoint: '/api/v1/market/fuel?$query');
      if (mounted && generation == _fuelRequest && farm == _farm) {
        setState(() =>
            _regional = result['status'] == 'AVAILABLE' ? result : const {});
      }
    } on ApiException {/* Keep any dated rates from the farm profile. */}
  }

  String get summary => [
        context.l10n.marketTitle,
        if (rates['petrol_rate_per_liter'] != null)
          '${context.l10n.isMalayalam ? "പെട്രോൾ" : "Petrol"} ₹${rates['petrol_rate_per_liter']}',
        if (rates['diesel_rate_per_liter'] != null)
          '${context.l10n.isMalayalam ? "ഡീസൽ" : "Diesel"} ₹${rates['diesel_rate_per_liter']}',
        if (isLoading && !_hasReference)
          (context.l10n.isMalayalam ? 'വിലകൾ തിരയുന്നു' : 'Loading prices')
        else if (prices.isEmpty)
          _hasReference
              ? _referenceSpeech(context.l10n.isMalayalam)
              : context.l10n.marketPriceUnavailable,
        for (final p in prices.take(2))
          p.spokenPrice(ml: context.l10n.isMalayalam)
      ].join('. ');
  String? _guestDistrict;
  String? _preview;
  static const _names = MarketDirectory.kerala;
  void _say(String text) {
    if (!mounted ||
        widget.embedded ||
        ModalRoute.of(context)?.isCurrent != true ||
        WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) {
      return;
    }
    TTSService.stop();
    TTSService.speak(text, language: context.l10n.isMalayalam ? 'ml' : 'en');
  }

  void _listen() {
    final ml = context.l10n.isMalayalam;
    if (_district.isEmpty) {
      _say(ml
          ? 'ജില്ലയുടെ പേര് കേൾക്കാൻ വലത്തെ അമ്പ് അമർത്തൂ. നിങ്ങളുടെ ജില്ല കേൾക്കുമ്പോൾ നടുവിലെ ശരി അടയാളം അമർത്തൂ.'
          : 'Tap the right arrow to hear each district. When you hear yours, tap the check mark in the middle.');
    } else {
      _say(
          '${ml ? _names[_district] ?? _district : _district}. ${prices.isEmpty && !_hasReference ? (errorMessage ?? summary) : summary}');
    }
  }

  void _browse(int step) {
    final districts = keralaDistricts.toList();
    final current = _preview ?? _guestDistrict;
    final index = current == null
        ? (step > 0 ? 0 : districts.length - 1)
        : (districts.indexOf(current) + step) % districts.length;
    final district = districts[index];
    setState(() => _preview = district);
    _say(context.l10n.isMalayalam ? _names[district]! : district);
  }

  Future<void> _chooseDistrict(String district) async {
    _preview = null;
    _guestDistrict = district;
    await _spokenSearch(searchController.text);
  }

  int _request = 0;
  (String, String, String)? _priceQuery;
  String get _district =>
      widget.report?.district ??
      (AppState.activeFarm.district.trim().isEmpty
          ? _guestDistrict ?? ''
          : AppState.activeFarm.district.trim());

  String get _state =>
      widget.report?.state ??
      (AppState.activeFarm.district.trim().isEmpty
          ? 'Kerala'
          : AppState.activeFarm.state);

  Future<void> _talkPrices() async {
    final place = LocationState(state: _state, district: _district);
    if (place.state.trim().isEmpty || place.district.trim().isEmpty) return;
    if (!TTSService.isMuted) {
      await TTSService.stop()
          .timeout(const Duration(milliseconds: 800), onTimeout: () {});
    }
    if (!mounted || place.state != _state || place.district != _district) {
      return;
    }
    await Navigator.push(
        context,
        MaterialPageRoute(
            builder: (_) => AIAssistantScreen(
                  voiceFirst: true,
                  voiceLocation: place,
                  startOffline: true,
                  startMarketReport: true,
                )));
  }

  bool get _canAskOffline {
    final week = MarketPrice.indiaTime(DateTime.now())
        .subtract(const Duration(days: 7))
        .toIso8601String()
        .split('T')
        .first;
    return _state.isNotEmpty &&
        prices.any((p) =>
            p.validated &&
            p.state == _state &&
            p.district == _district &&
            p.observationDate != null &&
            p.observationDate!.compareTo(week) >= 0 &&
            p.mandi?.trim().isNotEmpty == true &&
            p.source?.isNotEmpty == true);
  }

  String activeCrop = '';
  Timer? _rollover;
  Timer? _speechDelay;
  late final AppLifecycleListener _lifecycle;
  DateTime? _lastRequest;

  void _scheduleRollover() {
    _rollover?.cancel();
    final now = MarketPrice.indiaTime(DateTime.now());
    final midnight = DateTime.utc(now.year, now.month, now.day + 1);
    _rollover = Timer(midnight.difference(now), () {
      if (!mounted) return;
      _scheduleRollover();
      if (WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed) {
        _loadPrices();
        _loadFuel();
      } else {
        _lastRequest = null;
      }
    });
  }

  void _resume() {
    _scheduleRollover();
    final last = _lastRequest;
    final now = DateTime.now().toUtc();
    if (last == null ||
        now.difference(last) >= const Duration(minutes: 15) ||
        !DateUtils.isSameDay(
            MarketPrice.indiaTime(last), MarketPrice.indiaTime(now))) {
      _loadPrices();
      _loadFuel();
    }
  }

  @override
  void initState() {
    super.initState();
    searchController.text = widget.initialCrop;
    activeCrop = marketCropQuery(widget.initialCrop);
    if (!widget.embedded && _district.isEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && _district.isEmpty && _preview == null) {
          _listen();
        }
      });
    }
    _loadedFarm = _farm;
    _lifecycle = AppLifecycleListener(onResume: _resume);
    _scheduleRollover();
    _loadFuel();
    _loadPrices();
  }

  @override
  void dispose() {
    _lifecycle.dispose();
    _rollover?.cancel();
    _speechDelay?.cancel();
    searchController.dispose();
    super.dispose();
  }

  static int _comparePrices(MarketPrice a, MarketPrice b) {
    final byDate = (b.observationDate ?? '').compareTo(a.observationDate ?? '');
    if (byDate != 0) return byDate;
    final byCrop = a.description(ml: false).compareTo(b.description(ml: false));
    if (byCrop != 0) return byCrop;
    return (a.mandi ?? '').compareTo(b.mandi ?? '');
  }

  Future<void> _loadPrices({String? crop}) async {
    final farm = _farm;
    _lastRequest = DateTime.now().toUtc();
    final request = ++_request;
    if (mounted) {
      setState(() {
        isLoading = true;
        errorMessage = null;
        if (crop != null) activeCrop = crop;
        final query = (_state, _district, activeCrop);
        if (_priceQuery != query) {
          _packDate = null;
          prices = const [];
          _priceQuery = query;
        }
        _support = null;
        _history = null;
      });
    }

    try {
      final district = _district;
      final state = _state;
      _visible = 20;
      if (district.isNotEmpty) {
        setState(() =>
            _support = SupportPrice.lookup(state, activeCrop, DateTime.now()));
        unawaited(_readHistory(state, district, activeCrop, request));
        final saved =
            (await DistrictPriceCache.read(state, district, activeCrop))
                .where((row) => SupportPrice.matches(activeCrop, row.crop))
                .toList();
        if (!mounted || request != _request || farm != _farm) return;
        if (prices.isEmpty && saved.isNotEmpty) {
          setState(() => prices = saved..sort(_comparePrices));
        } else if (prices.isEmpty) {
          final pack = await EdgeKnowledgeService().loadLocalPack(state);
          if (!mounted || request != _request || farm != _farm) return;
          if (pack != null && pack.districtPricePriors.isNotEmpty) {
            final dLow = district.trim().toLowerCase();
            final cLow = (crop ?? activeCrop).trim().toLowerCase();
            final offlineRows = pack.districtPricePriors
                .where((r) =>
                    (r['district'] ?? '').toString().trim().toLowerCase() ==
                        dLow &&
                    (cLow.isEmpty ||
                        (r['crop'] ?? '')
                            .toString()
                            .toLowerCase()
                            .contains(cLow)))
                .map((r) => MarketPrice(
                      crop: (r['crop'] ?? 'Unknown crop').toString(),
                      variety: r['variety']?.toString(),
                      grade: r['grade']?.toString(),
                      price: (r['modal_price'] as num?)?.toDouble() ?? 0,
                      unit: (r['unit'] ?? 'quintal').toString(),
                      mandi: r['mandi']?.toString(),
                      source: r['official_source']?.toString(),
                      observationDate: r['observation_date']?.toString(),
                      isLive: false,
                    ))
                .where((p) =>
                    p.price > 0 && SupportPrice.matches(activeCrop, p.crop))
                .toList()
              ..sort(_comparePrices);
            if (offlineRows.isNotEmpty) {
              setState(() {
                _packDate = pack.generatedAt.split('T').first;
                prices = offlineRows;
              });
            }
          }
        }
      }
      var result = district.trim().isEmpty
          ? const <MarketPrice>[]
          : await marketService.fetchMandiPrices(
              district,
              crop ?? activeCrop,
              state: state,
            );
      if (!mounted || request != _request || farm != _farm) return;
      result = result
          .where((row) => SupportPrice.matches(activeCrop, row.crop))
          .toList()
        ..sort(_comparePrices);
      setState(() {
        if (result.isNotEmpty) {
          _packDate = null;
          prices = result;
        } else if (prices.isNotEmpty) {
          errorMessage = 'No newer prices available';
        }
        isLoading = false;
      });
    } catch (_) {
      if (!mounted || request != _request || farm != _farm) return;
      setState(() {
        errorMessage = context.l10n.isMalayalam
            ? 'വിപണി നിരക്കുകൾ ലഭ്യമാക്കാൻ സാധിച്ചില്ല. ദയവായി വീണ്ടും ശ്രമിക്കുക.'
            : 'Unable to load market prices. Please try again.';
        isLoading = false;
      });
    }
  }

  Future<void> _searchCrop(String query) =>
      _loadPrices(crop: marketCropQuery(query));

  Future<void> _spokenSearch(String query) async {
    final request = _request + 1;
    _speechDelay?.cancel();
    bool spokeSaved = false;
    final delay = _speechDelay = Timer(const Duration(seconds: 4), () {
      if (mounted && request == _request && _preview == null) {
        spokeSaved = prices.isNotEmpty || _hasReference;
        _listen();
      }
    });
    try {
      await _searchCrop(query);
      if (!spokeSaved && mounted && request == _request && _preview == null) {
        _listen();
      }
    } finally {
      delay.cancel();
    }
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    if (_loadedFarm != _farm) {
      _loadedFarm = _farm;
      ++_request;
      ++_fuelRequest;
      _regional = const {};
      _packDate = null;
      _support = null;
      _history = null;
      prices = const [];
      errorMessage = null;
      isLoading = true;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        _loadPrices();
        _loadFuel();
      });
    }
    final l10n = context.l10n;
    final ml = l10n.isMalayalam;
    final diesel = rates['diesel_rate_per_liter'] as num?;
    final location = widget.report == null
        ? _district
        : '$_district, ${widget.report!.state}';
    Widget rate(String title, num? amount, Color accent) => Expanded(
        child: Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
                color: accent.withValues(alpha: 0.06),
                borderRadius: BorderRadius.circular(16),
                border: Border.all(color: accent.withValues(alpha: 0.4))),
            child:
                Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title,
                  style: TextStyle(color: accent, fontWeight: FontWeight.bold)),
              FittedBox(
                  child: Text(
                      amount == null ? '—' : '₹${amount.toStringAsFixed(2)}',
                      style: const TextStyle(
                          fontSize: 24, fontWeight: FontWeight.w900))),
              const Text('/ L')
            ])));

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: widget.embedded
          ? null
          : AppBar(
              actions: [
                IconButton(
                    onPressed: _listen, icon: const Icon(Icons.volume_up))
              ],
              backgroundColor: Colors.green,
              foregroundColor: Colors.white,
              title: Text(
                l10n.marketTitle,
                style: const TextStyle(
                    color: Colors.white, fontWeight: FontWeight.bold),
              ),
            ),
      body: RefreshIndicator(
        onRefresh: () async {
          await Future.wait([_loadPrices(crop: activeCrop), _loadFuel()]);
        },
        child: ListView(
          key: const PageStorageKey('farm-prices'),
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.all(16),
          children: [
            if (widget.report == null &&
                AppState.activeFarm.district.trim().isEmpty)
              Column(children: [
                if (!widget.embedded)
                  Row(children: [
                    IconButton(
                        icon: const Icon(Icons.arrow_back_ios_new),
                        onPressed: () => _browse(-1)),
                    Expanded(
                        child: FilledButton.icon(
                      onPressed: _preview == null
                          ? null
                          : () => _chooseDistrict(_preview!),
                      icon: const Icon(Icons.check),
                      label: Text(_preview == null
                          ? (ml ? 'ജില്ല' : 'District')
                          : (ml ? _names[_preview]! : _preview!)),
                    )),
                    IconButton(
                        icon: const Icon(Icons.arrow_forward_ios),
                        onPressed: () => _browse(1)),
                  ]),
                const SizedBox(height: 8),
                DropdownButtonFormField<String>(
                  key: ValueKey(_guestDistrict),
                  isExpanded: true,
                  initialValue: _guestDistrict,
                  decoration: InputDecoration(
                    labelText: ml ? 'കേരളത്തിലെ ജില്ല' : 'Kerala district',
                    border: const OutlineInputBorder(),
                  ),
                  items: [
                    for (final district in keralaDistricts.toList()..sort())
                      DropdownMenuItem(
                          value: district,
                          child:
                              Text(district, overflow: TextOverflow.ellipsis)),
                  ],
                  onChanged: (district) {
                    if (district == null) return;
                    _chooseDistrict(district);
                  },
                )
              ])
            else ...[
              Text(ml ? 'ദിവസത്തെ വിപണി വില' : 'Daily market report',
                  key: const Key('daily-market-report'),
                  style: const TextStyle(
                      fontWeight: FontWeight.bold, fontSize: 20)),
              Text([
                location,
                if (prices.isNotEmpty && prices.first.observationDate != null)
                  prices.first.isLive
                      ? (ml ? 'ഇന്ന്' : 'Today')
                      : prices.first.observationDate!
              ].join(' · ')),
            ],
            const SizedBox(height: 12),
            if (widget.report == null)
              OutlinedButton.icon(
                  key: const Key("national-directory"),
                  icon: const Icon(Icons.travel_explore),
                  label:
                      Text(ml ? 'ഇന്ത്യയിലെ വിപണികൾ' : 'Markets across India'),
                  onPressed: () async {
                    final selected = await Navigator.push<ReportingDistrict>(
                        context,
                        MaterialPageRoute(
                            builder: (_) => MarketDirectory(ml: ml)));
                    if (!context.mounted || selected == null) return;
                    await Navigator.push(
                        context,
                        MaterialPageRoute(
                            builder: (_) => MarketScreen(
                                report: selected, initialCrop: activeCrop)));
                  }),
            if (location.isEmpty)
              Text(ml
                  ? 'വിപണി വിലകൾ കാണാൻ ജില്ല തിരഞ്ഞെടുക്കുക.'
                  : 'Choose a district to check market prices.')
            else ...[
              if (_canAskOffline)
                FilledButton.icon(
                    key: const Key('market-talk-offline'),
                    onPressed: _talkPrices,
                    icon: const Icon(Icons.record_voice_over_rounded),
                    label: Text(ml
                        ? 'സൂക്ഷിച്ച വില ചോദിക്കാം · ഓഫ്‌ലൈൻ'
                        : 'Ask about saved prices offline')),
              const SizedBox(height: 8),
              VoiceTextField(
                controller: searchController,
                searchAction: true,
                hintText: l10n.marketSearchHint,
                onSubmitted: _searchCrop,
                onVoiceSubmitted: _spokenSearch,
              ),
              const SizedBox(height: 12),
              if (widget.embedded || widget.plotId != null)
                ExpansionTile(
                    key: const PageStorageKey('market-trip-details'),
                    tilePadding: EdgeInsets.zero,
                    leading: const Icon(Icons.local_shipping_outlined),
                    title: Text(ml
                        ? 'യാത്രാച്ചെലവും ഇന്ധനവിലയും'
                        : 'Transport and fuel'),
                    children: [
                      if (widget.embedded)
                        Card(
                            color: Colors.white,
                            margin: EdgeInsets.zero,
                            elevation: 0,
                            shape: RoundedRectangleBorder(
                                side: const BorderSide(color: Colors.black12),
                                borderRadius: BorderRadius.circular(24)),
                            child: Padding(
                                padding: const EdgeInsets.all(20),
                                child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Row(children: [
                                        Expanded(
                                            child: Text(
                                                ml
                                                    ? 'പെട്രോൾ & ഡീസൽ വില'
                                                    : 'Petrol & diesel prices',
                                                style: const TextStyle(
                                                    fontSize: 18,
                                                    fontWeight:
                                                        FontWeight.w800))),
                                        const Icon(
                                            Icons.local_gas_station_outlined,
                                            color: Colors.deepOrange)
                                      ]),
                                      Text([
                                        if (rates['geographic_resolution'] ==
                                            'STATE')
                                          '${AppState.activeFarm.state} (${ml ? "സംസ്ഥാന നിരക്ക്" : "State rate"})'
                                        else
                                          location,
                                        if (rates['source'] != null)
                                          rates['source'].toString(),
                                        if (rates['effective_date'] != null)
                                          rates['effective_date'].toString()
                                      ].join(' · ')),
                                      const SizedBox(height: 16),
                                      Row(children: [
                                        rate(
                                            ml ? 'പെട്രോൾ' : 'Petrol',
                                            rates['petrol_rate_per_liter']
                                                as num?,
                                            Colors.orange.shade900),
                                        const SizedBox(width: 10),
                                        rate(ml ? 'ഡീസൽ' : 'Diesel', diesel,
                                            Colors.teal.shade800)
                                      ]),
                                      const SizedBox(height: 14),
                                      if (diesel == null)
                                        Text(ml
                                            ? 'ഡീസൽ നിരക്ക് ലഭ്യമല്ല'
                                            : 'Diesel price unavailable'),
                                    ]))),
                      if (widget.plotId != null)
                        MarketTripCard(
                            key: ValueKey(widget.plotId),
                            plotId: widget.plotId!,
                            rates: rates,
                            ml: ml),
                      const SizedBox(height: 18),
                    ]),
              if (isLoading) ...[
                const LinearProgressIndicator(),
                const SizedBox(height: 12),
                Text(ml
                    ? 'വിലകൾ പരിശോധിക്കുന്നു. കുറച്ചു സമയം എടുത്തേക്കാം.'
                    : 'Checking market prices. This may take a minute.'),
              ],
              if (prices.isEmpty && activeCrop.isEmpty && !_hasReference)
                _listenToSupportPrices(ml),
              if (_packDate != null)
                Text('Saved knowledge pack \u00b7 $_packDate'),
              if (prices.isNotEmpty && (isLoading || errorMessage != null))
                ListTile(
                  leading: const Icon(Icons.history),
                  title: Text(ml
                      ? 'സൂക്ഷിച്ച പഴയ വിലകൾ. വിൽക്കുന്നതിന് മുമ്പ് വില ഉറപ്പാക്കൂ.'
                      : 'Saved prices. Confirm with the buyer before selling.'),
                  trailing: isLoading
                      ? null
                      : IconButton(
                          onPressed: _loadPrices,
                          icon: const Icon(Icons.refresh)),
                ),
              if (_hasReference && prices.isEmpty) _referenceCard(ml),
              if (prices.isEmpty && !_hasReference && errorMessage != null)
                _ErrorState(message: errorMessage!, onRetry: _loadPrices)
              else if (prices.isEmpty && !_hasReference && !isLoading)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 48),
                  child: Center(
                    child: Text(
                      l10n.marketPriceUnavailable,
                      textAlign: TextAlign.center,
                      style: const TextStyle(color: Colors.grey, fontSize: 15),
                    ),
                  ),
                )
              else
                ...prices.take(_visible).map((p) => _marketCard(p, l10n)),
              if (_hasReference && prices.isNotEmpty) _referenceCard(ml),
              if (prices.length > _visible)
                OutlinedButton.icon(
                    onPressed: () => setState(() => _visible += 20),
                    icon: const Icon(Icons.expand_more),
                    label: Text(ml ? 'കൂടുതൽ വിലകൾ' : 'More prices')),
            ],
          ],
        ),
      ),
    );
  }

  IconData _cropIconFor(String crop) {
    final c = crop.toLowerCase();
    if (c.contains('paddy') ||
        c.contains('rice') ||
        c.contains('wheat') ||
        c.contains('maize') ||
        c.contains('ragi') ||
        c.contains('millet')) {
      return Icons.grass_rounded;
    }
    if (c.contains('banana') ||
        c.contains('mango') ||
        c.contains('orange') ||
        c.contains('apple') ||
        c.contains('lemon') ||
        c.contains('lime') ||
        c.contains('pineapple') ||
        c.contains('papaya') ||
        c.contains('coconut') ||
        c.contains('copra')) {
      return Icons.local_florist_rounded;
    }
    if (c.contains('pepper') ||
        c.contains('ginger') ||
        c.contains('turmeric') ||
        c.contains('cardamom') ||
        c.contains('chilli') ||
        c.contains('spice') ||
        c.contains('clove')) {
      return Icons.spa_rounded;
    }
    return Icons.eco_rounded;
  }

  Widget _listenToSupportPrices(bool ml) {
    final now = DateTime.now();
    final policies = [
      for (final crop in ['paddy', 'groundnut'])
        SupportPrice.lookup(_state, crop, now)
    ].whereType<SupportPrice>();
    if (policies.isEmpty) return const SizedBox.shrink();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const SizedBox(height: 12),
      Text(ml
          ? 'സർക്കാർ നിരക്കുകൾ • ചന്തവിലയല്ല'
          : 'Government rates • local offers may differ'),
      for (final policy in policies)
        OutlinedButton.icon(
          icon: const Icon(Icons.volume_up_rounded),
          label: Text(
              '${policy.title(ml)} • ₹${policy.amount}/${ml ? "കിലോ" : "kg"}'),
          onPressed: () =>
              TTSService.speak(policy.speak(ml), language: ml ? 'ml' : 'en'),
        ),
    ]);
  }

  Widget _referenceCard(bool ml) {
    final policy = _support;
    final history = _history;
    return Card(
        child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(children: [
                  Expanded(
                      child: Text(
                          policy?.title(ml) ??
                              (ml ? 'പഴയ വില' : 'Historical reference'),
                          style: const TextStyle(fontWeight: FontWeight.bold))),
                  IconButton(
                      tooltip: ml ? 'വില കേൾക്കുക' : 'Listen to reference',
                      icon: const Icon(Icons.volume_up_rounded),
                      onPressed: () => TTSService.speak(_referenceSpeech(ml),
                          language: ml ? 'ml' : 'en')),
                ]),
                if (prices.isEmpty && !isLoading)
                  Text(ml
                      ? 'ഇന്നത്തെ പ്രാദേശിക വില ഉറപ്പിക്കാനായില്ല.'
                      : 'No verified local quote today.'),
                if (policy != null) ...[
                  Text('₹${policy.amount}/${ml ? "കിലോ" : "kg"}',
                      style: Theme.of(context).textTheme.headlineSmall),
                  Text(policy.advice(ml)),
                  TextButton(
                      onPressed: () => launchUrl(Uri.parse(policy.url)),
                      child: Text(policy.source)),
                ],
                if (history != null) ...[
                  const Divider(),
                  Text(history.describe(ml)),
                  TextButton(
                      onPressed: () => launchUrl(Uri.parse(
                          'https://www.ecostat.kerala.gov.in/dataset/69?search=${history.crop}&sort_by=date&sort_order=desc')),
                      child: const Text('Kerala DES · 69')),
                ],
                if (prices.isEmpty && !isLoading)
                  TextButton.icon(
                      onPressed: _loadPrices,
                      icon: const Icon(Icons.refresh),
                      label: Text(ml
                          ? 'ഇന്നത്തെ വില വീണ്ടും നോക്കൂ'
                          : 'Retry today’s local price')),
              ],
            )));
  }

  Widget _marketCard(MarketPrice marketPrice, AppLocalizations l10n) {
    final change = marketPrice.changePercent;
    final changeText = change == null
        ? '—'
        : '${change >= 0 ? '+' : ''}${change.toStringAsFixed(1)}%';
    final sourceText = marketPrice.source?.trim().isNotEmpty == true
        ? marketPrice.source!
        : (l10n.isMalayalam ? 'ലഭ്യമല്ല' : 'Unavailable');
    final dateText = marketPrice.observationDate?.trim().isNotEmpty == true
        ? marketPrice.observationDate!
        : (l10n.isMalayalam ? 'തീയതി ലഭ്യമല്ല' : 'Date unavailable');

    return Card(
      elevation: 3,
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                CircleAvatar(
                  backgroundColor: const Color(0xFFE8F5E9),
                  child: Icon(
                    _cropIconFor(marketPrice.crop),
                    color: const Color(0xFF1B5E20),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        marketPrice.description(ml: l10n.isMalayalam),
                        style: const TextStyle(
                            fontWeight: FontWeight.bold, fontSize: 16),
                      ),
                      if (marketPrice.mandi != null &&
                          marketPrice.mandi!.isNotEmpty)
                        Text(
                          marketPrice.mandi!,
                          style: const TextStyle(
                              color: Colors.black87, fontSize: 13),
                          overflow: TextOverflow.ellipsis,
                        ),
                    ],
                  ),
                ),
                const SizedBox(width: 4),
                IconButton(
                  tooltip:
                      l10n.isMalayalam ? 'വില കേൾക്കുക' : 'Listen to price',
                  icon: const Icon(Icons.volume_up_rounded,
                      color: Color(0xFF1B5E20)),
                  onPressed: () {
                    TTSService.speak(
                      marketPrice.spokenPrice(ml: l10n.isMalayalam),
                      language: l10n.isMalayalam ? 'ml' : 'en',
                    );
                  },
                ),
                if (changeText != '—')
                  Text(
                    changeText,
                    style: TextStyle(
                      color: (marketPrice.changePercent ?? 0) >= 0
                          ? Colors.green
                          : Colors.red,
                      fontWeight: FontWeight.bold,
                      fontSize: 15,
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 4,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text(marketPrice.priceLabel,
                    style: const TextStyle(
                        fontWeight: FontWeight.bold,
                        fontSize: 17,
                        color: Color(0xFF1B5E20))),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                  decoration: BoxDecoration(
                    color: marketPrice.isLive
                        ? const Color(0xFFE8F5E9)
                        : const Color(0xFFF5F5F5),
                    borderRadius: BorderRadius.circular(4),
                    border: Border.all(
                      color: marketPrice.isLive
                          ? Colors.green
                          : Colors.grey.shade400,
                    ),
                  ),
                  child: Text(
                    marketPrice.isLive
                        ? (l10n.isMalayalam ? 'തത്സമയം' : 'LIVE')
                        : (l10n.isMalayalam ? 'മണ്ടി നിരക്ക്' : 'MANDI REPORT'),
                    style: TextStyle(
                      fontSize: 10,
                      fontWeight: FontWeight.bold,
                      color: marketPrice.isLive
                          ? Colors.green.shade800
                          : Colors.black54,
                    ),
                  ),
                ),
              ],
            ),
            const Divider(height: 16),
            Text(
              l10n.isMalayalam
                  ? 'ഉറവിടം: $sourceText • $dateText'
                  : 'Source: $sourceText • $dateText',
              style: const TextStyle(fontSize: 11, color: Colors.black54),
            ),
          ],
        ),
      ),
    );
  }
}

class _ErrorState extends StatelessWidget {
  final String message;
  final Future<void> Function() onRetry;

  const _ErrorState({required this.message, required this.onRetry});

  @override
  Widget build(BuildContext context) {
    final l10n = context.l10n;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 32),
      child: Column(
        children: [
          const Icon(Icons.cloud_off, color: Colors.redAccent, size: 42),
          const SizedBox(height: 12),
          Text(message, textAlign: TextAlign.center),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: onRetry,
            icon: const Icon(Icons.refresh),
            label: Text(l10n.actionRetry),
          ),
        ],
      ),
    );
  }
}
