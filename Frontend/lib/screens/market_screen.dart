import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/app_state.dart';
import '../l10n/app_localizations.dart';
import '../services/market_service.dart';
import '../services/api_service.dart';
import '../widgets/voice_text_field.dart';
import '../widgets/market_trip_card.dart';

class MarketScreen extends ConsumerStatefulWidget {
  final bool embedded;
  final dynamic fuel;
  final double? area;
  final int? plotId;
  const MarketScreen(
      {super.key, this.embedded = false, this.fuel, this.area, this.plotId});

  @override
  ConsumerState<MarketScreen> createState() => MarketScreenState();
}

class MarketScreenState extends ConsumerState<MarketScreen> {
  final TextEditingController searchController = TextEditingController();
  final MarketService marketService = const MarketService();

  List<MarketPrice> prices = const [];
  bool isLoading = true;
  String? errorMessage;
  Map? _regional;
  Map get rates =>
      _regional ?? (widget.fuel is Map ? widget.fuel as Map : const {});
  Future<void> _loadFuel() async {
    if (!widget.embedded || AppState.activeFarm.district.isEmpty) return;
    final query = Uri(queryParameters: {
      'district': AppState.activeFarm.district,
      'state': AppState.activeFarm.state
    }).query;
    try {
      final result = await ApiService.requestJson(
          method: 'GET', endpoint: '/api/v1/market/fuel?$query');
      if (mounted && result['status'] == 'AVAILABLE') {
        setState(() => _regional = result);
      }
    } on ApiException {/* Keep any dated rates from the farm profile. */}
  }

  String get summary => [
        context.l10n.marketTitle,
        if (rates['petrol_rate_per_liter'] != null)
          '${context.l10n.isMalayalam ? "പെട്രോൾ" : "Petrol"} ₹${rates['petrol_rate_per_liter']}',
        if (rates['diesel_rate_per_liter'] != null)
          '${context.l10n.isMalayalam ? "ഡീസൽ" : "Diesel"} ₹${rates['diesel_rate_per_liter']}',
        if (isLoading)
          (context.l10n.isMalayalam ? 'വിലകൾ തിരയുന്നു' : 'Loading prices')
        else if (prices.isEmpty)
          context.l10n.marketPriceUnavailable,
        for (final p in prices.take(5))
          '${p.isLive ? "" : context.l10n.isMalayalam ? "പഴയ നിരക്ക് " : "Reference price "}${p.crop} ₹${p.price} / ${p.unit}'
      ].join('. ');
  String activeCrop = '';

  @override
  void initState() {
    super.initState();
    _loadFuel();
    _loadPrices();
  }

  @override
  void dispose() {
    searchController.dispose();
    super.dispose();
  }

  Future<void> _loadPrices({String? crop}) async {
    if (mounted) {
      setState(() {
        isLoading = true;
        errorMessage = null;
        prices = const [];
        if (crop != null) activeCrop = crop;
      });
    }

    try {
      final district = AppState.activeFarm.district;
      final result = district.trim().isEmpty
          ? const <MarketPrice>[]
          : await marketService.fetchMandiPrices(
              district,
              crop ?? activeCrop,
            );
      if (!mounted) return;
      setState(() {
        prices = result;
        isLoading = false;
      });
    } on MarketServiceException catch (error) {
      if (!mounted) return;
      setState(() {
        errorMessage = error.message;
        isLoading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        errorMessage = context.l10n.isMalayalam
            ? 'വിപണി നിരക്കുകൾ ലഭ്യമാക്കാൻ സാധിച്ചില്ല. ദയവായി വീണ്ടും ശ്രമിക്കുക.'
            : 'Unable to load market prices. Please try again.';
        isLoading = false;
      });
    }
  }

  Future<void> _searchCrop(String query) => _loadPrices(crop: query.trim());

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final l10n = context.l10n;
    final ml = l10n.isMalayalam;
    final diesel = rates['diesel_rate_per_liter'] as num?;
    final location = AppState.activeFarm.district;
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
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(children: [
                              Expanded(
                                  child: Text(
                                      ml
                                          ? 'പെട്രോൾ & ഡീസൽ വില'
                                          : 'Petrol & diesel prices',
                                      style: const TextStyle(
                                          fontSize: 18,
                                          fontWeight: FontWeight.w800))),
                              const Icon(Icons.local_gas_station_outlined,
                                  color: Colors.deepOrange)
                            ]),
                            Text([
                              location,
                              if (rates['geographic_resolution'] == 'STATE')
                                AppState.activeFarm.state,
                              if (rates['source'] != null)
                                rates['source'].toString(),
                              if (rates['effective_date'] != null)
                                rates['effective_date'].toString()
                            ].join(' · ')),
                            const SizedBox(height: 16),
                            Row(children: [
                              rate(
                                  ml ? 'പെട്രോൾ' : 'Petrol',
                                  rates['petrol_rate_per_liter'] as num?,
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
            Text('${l10n.marketTitle} · $location',
                style:
                    const TextStyle(fontWeight: FontWeight.bold, fontSize: 18)),
            const SizedBox(height: 12),
            VoiceTextField(
              controller: searchController,
              hintText: l10n.marketSearchHint,
              onSubmitted: _searchCrop,
            ),
            const SizedBox(height: 20),
            if (isLoading)
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 48),
                child: Center(child: CircularProgressIndicator()),
              )
            else if (errorMessage != null)
              _ErrorState(message: errorMessage!, onRetry: _loadPrices)
            else if (prices.isEmpty)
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
              ...prices.map((p) => _marketCard(p, l10n)),
          ],
        ),
      ),
    );
  }

  Widget _marketCard(MarketPrice marketPrice, AppLocalizations l10n) {
    final change = marketPrice.changePercent;
    final changeText = change == null
        ? '—'
        : '${change >= 0 ? '+' : ''}${change.toStringAsFixed(1)}%';
    final sourceText = marketPrice.source ??
        (l10n.isMalayalam
            ? 'അഗ്മാർക്ക്നെറ്റ് റഫറൻസ്'
            : 'APMC Market Reference');
    final dateText = marketPrice.observationDate ??
        (l10n.isMalayalam ? 'രേഖപ്പെടുത്തിയ തീയതി' : 'Recorded Observation');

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
                const CircleAvatar(
                  backgroundColor: Color(0xFFE8F5E9),
                  child: Icon(Icons.agriculture, color: Colors.green),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        marketPrice.crop,
                        style: const TextStyle(
                            fontWeight: FontWeight.bold, fontSize: 16),
                        overflow: TextOverflow.ellipsis,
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
                const SizedBox(width: 8),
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
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Flexible(
                  child: Builder(
                    builder: (context) {
                      final priceLabel =
                          '₹${marketPrice.price.toStringAsFixed(2)} / ${marketPrice.unit}';
                      return Text(
                        priceLabel,
                        style: const TextStyle(
                          fontWeight: FontWeight.bold,
                          fontSize: 18,
                          color: Color(0xFF1B5E20),
                        ),
                        overflow: TextOverflow.ellipsis,
                      );
                    },
                  ),
                ),
                const SizedBox(width: 8),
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
                        : (l10n.isMalayalam ? 'റഫറൻസ്' : 'REFERENCE'),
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
