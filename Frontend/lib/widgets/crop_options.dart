import '../utils/crop_scenario.dart';
import '../core/api_config.dart';
import '../services/api_service.dart';
import '../utils/http_json.dart';
import '../utils/crop_planning.dart';
import 'crop_reason.dart';
import 'package:flutter/material.dart';
import '../services/planting_cycle.dart';
import '../utils/decision_evidence_utils.dart';

class CropOptions extends StatefulWidget {
  final Map status;
  final String? current;
  final bool ml;
  final ValueChanged<String>? onAsk;
  const CropOptions(
      {super.key,
      required this.status,
      this.current,
      this.ml = false,
      this.onAsk});

  @override
  State<CropOptions> createState() => _CropOptionsState();
}

class _CropOptionsState extends State<CropOptions> {
  Map get status => widget.status;
  bool get ml => widget.ml;
  String? get current => widget.current;
  ValueChanged<String>? get onAsk => widget.onAsk;
  Map<String, Quote> quotes = {};
  int revision = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(CropOptions oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.status['plot_district'] != status['plot_district'] ||
        oldWidget.status['plot_state'] != status['plot_state'] ||
        oldWidget.status['district_yield_history'] !=
            status['district_yield_history']) {
      _load();
    }
  }

  Future<void> _load() async {
    final request = ++revision;
    quotes = {};
    final district = status['plot_district'];
    final history = status['district_yield_history'];
    if (status['plot_state'] != 'Kerala' ||
        district is! String ||
        district.trim().isEmpty ||
        history is! Map ||
        history.isEmpty) {
      return;
    }
    try {
      final uri = Uri.parse('${ApiConfig.baseUrl}/api/v1/market/prices')
          .replace(queryParameters: {'state': 'Kerala', 'district': district});
      final response = await ApiService.requestWithAuth(
          method: 'GET', uri: uri, timeout: const Duration(seconds: 30));
      if (!mounted || revision != request || response.statusCode != 200) return;
      final rows = decodeJsonUtf8(response);
      if (rows is List) {
        final local = localQuotes(rows, district, DateTime.now());
        setState(() => quotes = local);
      }
    } catch (_) {
      // The calendar and the input calculator remain usable without prices.
    }
  }

  @override
  Widget build(BuildContext context) {
    final telemetry = status['telemetry'];
    final verified = status['byCrop'];
    final cards = <Widget>[];
    final labels = <String>[];
    if (verified is Map) {
      for (final row in verified.values.whereType<Map>()) {
        final name = '${row['crop_name'] ?? ''}'.trim();
        if (name.isEmpty ||
            !isVerifiedFinancialScenario(row) ||
            sameCrop(current, '${row['crop_id']}', name)) {
          continue;
        }
        labels.add(name);
        cards.add(_option(name, '${row['crop_id']}', row, cards.isEmpty, [
          if (row['main_risks'] is List)
            ...(row['main_risks'] as List).whereType<String>().take(2),
        ]));
      }
    }
    final financial = cards.isNotEmpty;
    final scenarios =
        financial ? <CropScenario>[] : cropScenarios(status, quotes, current);
    final pick =
        scenarios.where((s) => s.canCompare && s.margin > 0).firstOrNull;
    if (!financial &&
        telemetry is Map &&
        telemetry['seasonal_candidates'] is List) {
      final gaps = status['missing_evidence'];
      if (gaps is List &&
          gaps.any(const {'location', 'plot_selection', 'area'}.contains)) {
        return Text(ml
            ? 'കൃഷിയിടവും വിസ്തീർണവും സ്ഥിരീകരിക്കുക.'
            : 'Confirm one plot, its location and area to see alternatives.');
      }
      final details = telemetry['seasonal_details'];
      final area = telemetry['area_acres'];
      final soil = telemetry['soilgrids'];
      final weather = telemetry['open_meteo'];
      final ids =
          (telemetry['seasonal_candidates'] as List).whereType<String>();
      for (final id in {if (pick != null) pick.id, ...ids}) {
        if (id.trim().isEmpty) continue;
        final info = details is Map && details[id] is Map
            ? details[id] as Map
            : const {};
        final name = info['crop_name']?.toString() ?? id.replaceAll('_', ' ');
        if (sameCrop(current, id, name) ||
            (current != null && current == _names[id])) {
          continue;
        }
        final window = '${info['window'] ?? telemetry['season'] ?? ''}'
            .replaceAll('_', ' ');
        final region = info['region'] ?? '';
        final comparison = historicalComparison(
            id,
            status['plot_state'] ?? region,
            info['window'] ?? '',
            area is num ? area.toDouble() : 0);
        final ph = status['lab_ph'] ?? (soil is Map ? soil['ph_level'] : null);
        final temp = (weather is Map ? weather['temperature_c'] : null) ??
            status['recent_temperature'];
        final range = info['ph_range'];
        final temperatures = info['temperature_range_c'] ??
            const {
              'banana': [16, 38],
              'paddy': [18, 37],
              'tapioca': [20, 38],
              'groundnut': [20, 38],
              'ginger': [18, 35]
            }[id];
        final label = ml ? (_names[id] ?? name) : name;
        labels.add(label);
        cards.add(_option(
            label,
            id,
            const {},
            false,
            [
              ml
                  ? switch (window) {
                      'PUNCHA' =>
                        'ഇത് പുഞ്ചക്കൃഷിക്ക് അനുയോജ്യമായ നടീൽ മാസമാണ്.',
                      'ALL SEASON' =>
                        'നടീൽ കലണ്ടർ പ്രകാരം ഈ മാസം നടാം. ജലലഭ്യത ഉറപ്പാക്കുക.',
                      _ => 'നടീൽ കലണ്ടർ പ്രകാരം ഈ മാസം $label നടാം.',
                    }
                  : 'The ${'$region $window'.trim()} planting window matches this month.',
              if (ph is num && range is List && range.length == 2)
                '${ml ? 'മണ്ണിന്റെ ഏകദേശ pH' : 'Estimated soil pH'} $ph · ${ml ? 'വിളയുടെ പരിധി' : 'crop range'} ${range.join('–')}'
              else
                ml
                    ? 'മണ്ണിന്റെ pH പരിശോധിക്കുക.'
                    : 'Check soil pH before planting.',
              if (temp is num &&
                  temperatures is List &&
                  temperatures.length == 2)
                '${ml ? 'താപനില' : 'Current temperature'} $temp°C · ${ml ? 'വിളയുടെ പരിധി' : 'crop range'} ${temperatures.join('–')}°C'
              else
                ml ? 'താപനില പരിശോധിക്കുക.' : 'Confirm the local temperature.',
              if (ml && id == 'paddy' && window == 'PUNCHA')
                'ഡിസംബർ–ജനുവരിയിൽ നടുമ്പോൾ ജലസേചനം ഉറപ്പാക്കണം.'
              else if (info['notes'] != null)
                '${info['notes']}',
              if (info['source'] != null)
                ml && '${info['source']}'.startsWith('KAU ')
                    ? 'കേരള കാർഷിക സർവകലാശാല · ${info['as_of'] ?? ''}'
                    : '${info['source']} · ${info['as_of'] ?? ''}',
            ],
            comparison: comparison,
            scenario: scenarios.where((s) => s.id == id).firstOrNull));
      }
    }
    if (!financial && telemetry is! Map) return const SizedBox.shrink();
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(
          pick == null
              ? (ml ? 'മറ്റ് വിളകൾ' : 'Alternative crops')
              : (ml
                  ? 'ആദ്യം പരിഗണിക്കാം · ${labels.first}'
                  : 'Leading option · ${labels.first}'),
          style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 17)),
      const SizedBox(height: 6),
      if (cards.isEmpty)
        Text(ml
            ? 'ഇപ്പോൾ മറ്റൊരു വിള നിർദേശിക്കാൻ വിവരങ്ങൾ പോരാ.'
            : 'No other crop matches the available planting windows and field checks. Review your location and season.')
      else ...[
        if (pick != null)
          Text(
              ml
                  ? 'നടീൽ സമയം, മണ്ണിന്റെ pH ${pick.ph}, ${pick.temp}°C താപനില എന്നിവ യോജിക്കുന്നു. പ്രാദേശിക വിലയും വിളവും അടിസ്ഥാനമാക്കിയുള്ള കണക്ക്.'
                  : 'Planting window, soil pH ${pick.ph} and ${pick.temp}°C fit this crop. The estimate uses local yields and prices.',
              style: const TextStyle(fontWeight: FontWeight.w600))
        else if (status['calendar_only'] == true)
          Text(ml
              ? 'കേരളത്തിലെ നടീൽ കലണ്ടർ അടിസ്ഥാനമാക്കിയ സാധ്യതകൾ. മണ്ണും ജലലഭ്യതയും പരിശോധിക്കുക.'
              : 'Kerala planting calendar only. Confirm soil and irrigation before planting.')
        else if (!financial)
          Text(ml
              ? 'ഈ സീസണിൽ പരിഗണിക്കാവുന്ന വിളകൾ. ലാഭം കണക്കാക്കാൻ വിള തിരഞ്ഞെടുക്കുക.'
              : 'Seasonal options only. Profit is unverified. Check irrigation and local conditions before planting.'),
        if (pick != null && cards.length > 1)
          Text(ml
              ? 'വിലയും വിളവും ലഭ്യമായ വിളകളിൽ വില 20% കുറഞ്ഞാലും ചെലവ് തിരികെ കിട്ടുന്നവയ്ക്ക് മുൻഗണന.'
              : 'Only crops with local prices, yields and matching soil and temperature qualify. We favor crops that still cover costs if prices fall 20%, then compare margins.'),
        if (cards.length == 1)
          cards.single
        else
          _CropPicker(
              key: ValueKey(status['plot_id']), labels: labels, cards: cards),
      ]
    ]);
  }

  Widget _option(
          String name, String id, Map row, bool best, List<String> reasons,
          {CropComparison? comparison, CropScenario? scenario}) =>
      Card(
          key: ValueKey(id),
          color: const Color(0xfff2f8f3),
          margin: const EdgeInsets.only(top: 10),
          child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(name,
                        style: const TextStyle(
                            fontWeight: FontWeight.bold,
                            fontSize: 16,
                            color: Color(0xff164830))),
                    if (scenario != null)
                      _ScenarioSummary(scenario, ml)
                    else if (comparison != null) ...[
                      Text(ml
                          ? '2023–24 കേരള കണക്ക് · നിങ്ങളുടെ വിസ്തീർണത്തിന്'
                          : 'Kerala 2023–24 · scaled to your plot'),
                      Text(
                          ml
                              ? 'കൃഷിച്ചെലവ് കഴിഞ്ഞുള്ള മിച്ചം ₹${comparison.output - comparison.cost}'
                              : 'Margin over Cost A ₹${comparison.output - comparison.cost}',
                          style: const TextStyle(
                              fontSize: 17,
                              fontWeight: FontWeight.w700,
                              color: Color(0xff164830))),
                      Text(ml
                          ? 'വിളമൂല്യം ₹${comparison.output} − കൃഷിച്ചെലവ് ₹${comparison.cost}'
                          : 'Output value ₹${comparison.output} − cultivation costs ₹${comparison.cost}'),
                      Text(ml
                          ? 'ഇത് ലാഭ പ്രവചനമല്ല. കുടുംബാംഗങ്ങളുടെ അധ്വാനവും ഭൂമിയുടെയും മൂലധനത്തിന്റെയും പലിശയും കണക്കാക്കിയിട്ടില്ല.'
                          : 'Historical comparison only. Excludes family labour and interest on land and fixed capital.'),
                      Text('Kerala DES · 2023–24 · ${comparison.table}',
                          style: const TextStyle(fontSize: 12)),
                    ],
                    for (final reason
                        in reasons.where((s) => s.trim().isNotEmpty))
                      Padding(
                          padding: const EdgeInsets.only(top: 4),
                          child: Text(reason,
                              style: const TextStyle(
                                  color: Color(0xff284438), height: 1.35))),
                    CropReason(
                        key: ValueKey((
                          id,
                          status['plot_state'],
                          status['telemetry']?['area_acres'],
                          status['plot_id']
                        )),
                        name: name,
                        id: id,
                        status: status,
                        item: row,
                        planningMargin: scenario?.margin,
                        best: best,
                        ml: ml),
                    if (onAsk != null)
                      TextButton(
                          onPressed: () => onAsk!(name),
                          child: Text(
                              ml ? 'കൂടുതൽ ചോദിക്കുക' : 'Ask about $name')),
                  ])));
  static const _names = {
    'paddy': 'നെല്ല്',
    'banana': 'വാഴ',
    'groundnut': 'നിലക്കടല',
    'coconut': 'തെങ്ങ്',
    'tapioca': 'കപ്പ',
    'ginger': 'ഇഞ്ചി',
    'vegetables': 'പച്ചക്കറികൾ'
  };
}

class _CropPicker extends StatefulWidget {
  const _CropPicker({super.key, required this.labels, required this.cards});
  final List<String> labels;
  final List<Widget> cards;
  @override
  State<_CropPicker> createState() => _CropPickerState();
}

class _CropPickerState extends State<_CropPicker> {
  Key? selected;
  @override
  Widget build(BuildContext context) {
    final active = widget.cards.any((card) => card.key == selected)
        ? selected
        : widget.cards.first.key;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Wrap(spacing: 6, children: [
        for (final (index, card) in widget.cards.indexed)
          ChoiceChip(
            label: Text(widget.labels[index]),
            selected: active == card.key,
            onSelected: (_) {
              FocusScope.of(context).unfocus();
              setState(() => selected = card.key);
            },
          )
      ]),
      for (final card in widget.cards)
        Offstage(
            key: card.key,
            offstage: active != card.key,
            child: TickerMode(enabled: active == card.key, child: card))
    ]);
  }
}

class _ScenarioSummary extends StatelessWidget {
  final CropScenario s;
  final bool ml;
  const _ScenarioSummary(this.s, this.ml);
  @override
  Widget build(BuildContext context) {
    final price = s.quote.price.toStringAsFixed(2);
    final kg = s.saleKg.toStringAsFixed(0);
    final floor = s.breakEven.toStringAsFixed(2);
    final percent = (s.fraction * 100).round();
    final heading = s.margin >= 0
        ? (ml ? 'സാധ്യതയുള്ള മിച്ചം' : 'Potential surplus')
        : (ml ? 'സാധ്യതയുള്ള നഷ്ടം' : 'Potential loss');
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text('$heading ₹${s.margin.abs()}',
          style: TextStyle(
              fontWeight: FontWeight.bold,
              fontSize: 20,
              color: s.margin >= 0
                  ? const Color(0xff164830)
                  : const Color(0xff953820))),
      Text(ml
          ? 'വിൽപ്പന ₹${s.sales} − കൃഷിച്ചെലവ് ₹${s.cost}'
          : 'Sales ₹${s.sales} − cultivation cost ₹${s.cost}'),
      Text(ml
          ? 'വിൽക്കാവുന്ന വിളവ് $kg കിലോ × ₹$price. ചെലവ് തിരിച്ചുപിടിക്കാൻ കിലോയ്ക്ക് ₹$floor വേണം.'
          : '$kg kg for sale at ₹$price/kg. Break-even price ₹$floor/kg.'),
      Text(ml
          ? 'വളം, ജൈവവളം എന്നിവയുടെ സൂചനാച്ചെലവ് ₹${s.fertilizer}. ഇത് വീണ്ടും കൂട്ടരുത്.'
          : 'Manure and fertilizer reference ₹${s.fertilizer}. Do not add this twice.'),
      if (s.irrigation == null)
        Text(ml
            ? 'ജലസേചനവും നീർവാർച്ചയും ഉറപ്പാക്കുക. മണ്ണ് പരിശോധിച്ച് വളത്തിന്റെ അളവ് തീരുമാനിക്കുക.'
            : 'Confirm irrigation, drainage and nutrient needs with a soil test before planting.'),
      if (!s.canCompare)
        Text(ml
            ? 'മണ്ണും കാലാവസ്ഥയും പരിശോധിച്ച ശേഷം മാത്രം തീരുമാനിക്കുക.'
            : 'Check soil and weather before deciding.'),
      Text(ml
          ? '2023–24 ലെ ചെലവും ${s.quote.day} ലെ വിലയും. കുടുംബാധ്വാനം, ഭൂമിയുടെയും മൂലധനത്തിന്റെയും പലിശ, അധിക വിപണന ചെലവ് എന്നിവ കുറച്ചിട്ടില്ല.'
          : '2023–24 costs and ${s.quote.day} prices. Harvest prices can change. Family labour, land and fixed capital interest and extra selling costs are excluded.'),
      ExpansionTile(
          key: PageStorageKey('method-${s.id}'),
          tilePadding: EdgeInsets.zero,
          title: Text(ml ? 'എങ്ങനെ കണക്കാക്കി?' : 'How was this calculated?'),
          children: [
            Text(ml
                ? 'വിസ്തീർണം ${s.acres.toStringAsFixed(2)} ഏക്കർ. ${s.district} ജില്ലയിലെ ${s.year} ശരാശരി വിളവ് ${s.yieldRate} ടൺ/ഹെക്ടർ. $percent% വിൽക്കാമെന്ന് കരുതി.'
                : '${s.acres.toStringAsFixed(2)} acres × ${s.yieldRate} t/ha after conversion to hectares. Assumes $percent% saleable. Source: Kerala DES EARAS, ${s.district}, ${s.year}.'),
            Text(ml
                ? 'AGMARKNET · ${s.district} · ${s.quote.day} · ${s.quote.markets} ചന്തകളിലെ മധ്യവില.'
                : 'AGMARKNET median of ${s.quote.markets} markets in ${s.district}, ${s.quote.day}.'),
            Text(ml
                ? 'കൃഷിച്ചെലവ് കേരള DES 2023–24 ജില്ലാ കണക്കാണ്. വളത്തിനുള്ള സംസ്ഥാന ശരാശരി ₹${s.fertilizer}. ഇത് വീണ്ടും കൂട്ടിയിട്ടില്ല.'
                : 'District Cost A from Kerala DES 2023–24. State manure and fertilizer reference ₹${s.fertilizer} for this area, already covered by the cost category.'),
            Text(ml
                ? 'വില 20% കുറഞ്ഞാൽ മിച്ചം ₹${s.downside}. ഇത് ഒരു സാധ്യത മാത്രമാണ്.'
                : 'If price falls 20%, the margin would be ₹${s.downside}. This is a stress test.'),
            if (s.soil.isNotEmpty)
              Text('${ml ? 'മണ്ണ്' : 'Soil'} · ${s.soil.replaceAll('_', ' ')}'),
          ]),
    ]);
  }
}
