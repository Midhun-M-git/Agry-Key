import 'package:flutter/material.dart';
import '../i18n/translations.dart';
import '../models/farm_models.dart';
import 'crop_video_backdrop.dart';
import '../services/farm_store.dart';

String _money(int paise) {
  final digits = (paise.abs() ~/ 100).toString();
  final split = digits.length - 3;
  final groups = <String>[];
  for (int end = split; end > 0; end -= 2) {
    groups.insert(0, digits.substring(end < 2 ? 0 : end - 2, end));
  }
  groups.add(digits.substring(split > 0 ? split : 0));
  final fraction = paise.abs() % 100;
  return '${paise < 0 ? "−" : ""}₹${groups.join(",")}${fraction == 0 ? "" : ".${fraction.toString().padLeft(2, '0')}"}';
}

String _returnLabel(int net, int cost, bool ml) {
  if (cost <= 0) return '';
  return ' · ${ml ? "ചെലവിന്മേലുള്ള വരുമാനം" : "Return on cost"} ${(net * 100 / cost).toStringAsFixed(1)}%';
}

class FrontPageIncomeCard extends StatefulWidget {
  final String langCode;
  final MeasuredPlot plot;
  final FarmKnowledgeBase? kb;
  final CropIncomePrediction? activeCrop;
  final bool isSowed;
  final ValueChanged<CropIncomePrediction> onSelectCrop;
  final ValueChanged<bool> onToggleSowed;
  final ValueChanged<String> onSpeakText;

  const FrontPageIncomeCard({
    super.key,
    required this.langCode,
    required this.plot,
    required this.kb,
    required this.activeCrop,
    required this.isSowed,
    required this.onSelectCrop,
    required this.onToggleSowed,
    required this.onSpeakText,
  });

  @override
  State<FrontPageIncomeCard> createState() => _FrontPageIncomeCardState();
}

class _FrontPageIncomeCardState extends State<FrontPageIncomeCard> {
  @override
  Widget build(BuildContext context) {
    final s = stringsFor(widget.langCode);
    final crop = widget.activeCrop;
    if (crop == null) {
      return Container(
        padding: const EdgeInsets.all(24),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(24),
          color: const Color(0xFF1B5E20),
        ),
        child: const Center(
          child: CircularProgressIndicator(color: Color(0xFFFFC107)),
        ),
      );
    }

    final ml = widget.langCode == 'ml';
    String name(CropIncomePrediction c) => ml
        ? const {
              'copra-milling': 'തെങ്ങ് / കൊപ്ര',
              'ragi': 'റാഗി (മുത്താറി)',
              'paddy-common': 'നെല്ല്',
              'paddy': 'നെല്ല്',
              'coconut': 'തെങ്ങ്',
              'banana': 'വാഴ',
              'tapioca': 'മരച്ചീനി / കപ്പ',
              'ginger': 'ഇഞ്ചി',
              'groundnut': 'നിലക്കടല',
              'vegetables': 'പച്ചക്കറികൾ',
              'maize': 'ചോളം'
            }[c.cropId] ??
            c.cropNameLocal
        : c.cropNameLocal;
    final net = crop.expectedNetIncomeInr;
    final hasMoney = crop.hasFinancialEstimate && crop.totalInputCostInr > 0;
    final allCrops = widget.kb?.allCrops ?? [crop];
    final srcBadge = () {
      switch (crop.priceSourceType) {
        case 'VALIDATED_FORECAST':
          return ml ? 'സാധൂകരിച്ച വില പ്രവചനം' : 'Validated price forecast';
        case 'LIVE_MANDI':
          return ml
              ? 'ഇന്നത്തെ വിപണി വില${crop.priceObservationDate != null ? ' · ${crop.priceObservationDate}' : ''}'
              : 'Live mandi price${crop.priceObservationDate != null ? ' · ${crop.priceObservationDate}' : ''}';
        case 'CACHED_MANDI':
          return ml
              ? 'വിപണി വില (${crop.priceObservationDate ?? "രേഖ"})'
              : 'Observed mandi price${crop.priceObservationDate != null ? ' · ${crop.priceObservationDate}' : ''}';
        default:
          return null;
      }
    }();
    return ClipRRect(
      borderRadius: BorderRadius.circular(24),
      child: Stack(
        children: [
          Positioned.fill(
            child: CropVideoBackdrop(
              cropId: crop.cropId,
              cropNameEn: crop.cropNameEn,
              isSowed: widget.isSowed,
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                    '${(ml ? "ലാഭം നോക്കുന്ന പ്ലാൻ" : "Income plan")} · ${widget.plot.areaAcres.toStringAsFixed(2)} ${s.acres}',
                    style: const TextStyle(
                        color: Color(0xffccf5e5),
                        fontSize: 12,
                        fontWeight: FontWeight.bold)),
                Text(name(crop),
                    style: const TextStyle(
                        color: Colors.white,
                        fontSize: 22,
                        fontWeight: FontWeight.w900)),
                const SizedBox(height: 10),
                SegmentedButton<bool>(
                    showSelectedIcon: false,
                    style: SegmentedButton.styleFrom(
                        backgroundColor: Colors.black26,
                        foregroundColor: Colors.white,
                        selectedBackgroundColor: Colors.white,
                        selectedForegroundColor: const Color(0xff185a28),
                        side: BorderSide.none,
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(10))),
                    segments: [
                      ButtonSegment(
                          value: false, label: Text(ml ? 'പ്ലാൻ' : s.planning)),
                      ButtonSegment(
                          value: true,
                          icon: const Icon(Icons.grass, size: 16),
                          label: Text(ml ? 'വിത്ത് ഇട്ടു' : s.seedsSowed))
                    ],
                    selected: {widget.isSowed},
                    onSelectionChanged: (v) => widget.onToggleSowed(v.first)),
                const SizedBox(height: 12),
                if (hasMoney) ...[
                  Text(_money(net * 100),
                      style: const TextStyle(
                          color: Colors.white,
                          fontWeight: FontWeight.w900,
                          fontSize: 32)),
                  Text(
                      '${ml ? "കണക്കാക്കിയ ലാഭം" : "Estimated net"}${_returnLabel(net, crop.totalInputCostInr, ml)}',
                      style: const TextStyle(
                          color: Colors.white, fontWeight: FontWeight.bold)),
                  const SizedBox(height: 6),
                  Text(
                      '${ml ? "വിൽപ്പന" : "Sales"} ${_money(crop.grossRevenueInr * 100)} · ${ml ? "ചെലവ്" : "Costs"} ${_money(crop.totalInputCostInr * 100)}',
                      style: const TextStyle(
                          color: Color(0xffd1fae5), fontSize: 12)),
                ] else ...[
                  Text(
                      ml ? 'കൃഷിയിടത്തിന് അനുയോജ്യം' : 'Suitable for this plot',
                      style: const TextStyle(
                          color: Colors.white,
                          fontWeight: FontWeight.w900,
                          fontSize: 22)),
                  const SizedBox(height: 4),
                  if (crop.marketPriceInrPerKg != null)
                    Text(
                        '${ml ? "വിപണി വില" : "Market price"}: ₹${crop.marketPriceInrPerKg!.toStringAsFixed(2)}/kg',
                        style: const TextStyle(
                            color: Color(0xffd1fae5),
                            fontSize: 13,
                            fontWeight: FontWeight.w600)),
                  if (crop.totalInputCostInr > 0)
                    Text(
                        '${ml ? "കൃഷി ചെലവ്" : "Cultivation cost"}: ${_money(crop.totalInputCostInr * 100)}',
                        style: const TextStyle(
                            color: Color(0xffd1fae5), fontSize: 12)),
                  Text(
                      ml
                          ? 'വ്യക്തമായ ലാഭ കണക്കിന് ചെലവും വിപണി വിലയും ചേർക്കുക.'
                          : 'Verified price & complete cost records required for net profit total.',
                      style: const TextStyle(
                          color: Color(0xffd1fae5), fontSize: 12)),
                ],
                if (srcBadge != null) ...[
                  const SizedBox(height: 6),
                  Container(
                    padding: const EdgeInsets.symmetric(
                        horizontal: 8, vertical: 3),
                    decoration: BoxDecoration(
                      color: Colors.black38,
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(srcBadge,
                        style: const TextStyle(
                            color: Color(0xffccf5e5), fontSize: 11)),
                  ),
                ],
                const SizedBox(height: 8),
                FilledButton.icon(
                    style: FilledButton.styleFrom(
                        backgroundColor: Colors.white,
                        foregroundColor: const Color(0xff185a28),
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(11))),
                    onPressed: () => widget.onSpeakText(hasMoney
                        ? (ml
                            ? '${name(crop)}. പ്രതീക്ഷിക്കുന്ന വരുമാനം $net രൂപ. ഉറപ്പില്ല.'
                            : '${name(crop)}. estimated net $net rupees. Actual income may differ.')
                        : (ml
                            ? '${name(crop)}. ഈ കൃഷിയിടത്തിന് അനുയോജ്യമായ വിളയാണ്.'
                            : '${name(crop)}. Suitable crop candidate for your plot.')),
                    icon: const Icon(Icons.volume_up_outlined, size: 18),
                    label: Text(s.listen)),
                if (!widget.isSowed && allCrops.length > 1) ...[
                  const SizedBox(height: 10),
                  SingleChildScrollView(
                    scrollDirection: Axis.horizontal,
                    child: Row(
                      children: allCrops.map((item) {
                        final sel = item.cropId == crop.cropId;
                        final chipText = item.hasFinancialEstimate
                            ? '${name(item)}  ${_money(item.expectedNetIncomeInr * 100)}'
                            : (item.marketPriceInrPerKg != null
                                ? '${name(item)}  ₹${item.marketPriceInrPerKg!.toStringAsFixed(1)}/kg'
                                : name(item));
                        return Padding(
                          padding: const EdgeInsets.only(right: 6),
                          child: ChoiceChip(
                            selected: sel,
                            showCheckmark: false,
                            label: Text(chipText),
                            selectedColor: const Color(0xFFFFC107),
                            color: WidgetStatePropertyAll(
                                sel ? const Color(0xFFFFC107) : Colors.black54),
                            side: BorderSide.none,
                            labelStyle: TextStyle(
                              color:
                                  sel ? const Color(0xFF1B5E20) : Colors.white,
                              fontWeight: FontWeight.w700,
                              fontSize: 12,
                            ),
                            onSelected: (_) => widget.onSelectCrop(item),
                          ),
                        );
                      }).toList(),
                    ),
                  ),
                ],
                const SizedBox(height: 14),
                Text(crop.rationaleLocal,
                    style: const TextStyle(
                        color: Colors.white, fontSize: 13, height: 1.4)),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _Figures {
  final int sales, costs;
  const _Figures(this.sales, this.costs);
  int get net => sales - costs;
}

class ManualIncomePlan extends StatefulWidget {
  const ManualIncomePlan(
      {super.key,
      required this.ml,
      required this.store,
      required this.initialCrop,
      required this.onRead,
      this.status,
      this.onRetry});
  final bool ml;
  final FarmStore? store;
  final CropVideoScene? initialCrop;
  final ValueChanged<String> onRead;
  final String? status;
  final VoidCallback? onRetry;

  @override
  State<ManualIncomePlan> createState() => _ManualIncomePlanState();
}

class _ManualIncomePlanState extends State<ManualIncomePlan> {
  final _plans = <CropVideoScene, _Figures>{};
  CropVideoScene? _selected;
  String? _error;
  static const _key = 'income_plans_v1';

  @override
  void initState() {
    super.initState();
    final data = widget.store?.read(_key);
    for (final crop in CropVideoScene.values) {
      final row = data?[crop.name];
      if (row is Map && row['sales'] is int && row['costs'] is int) {
        _plans[crop] = _Figures(row['sales'], row['costs']);
      }
    }
  }

  Future<void> _edit(CropVideoScene crop, String name) async {
    final result = await showModalBottomSheet<({_Figures? figures})>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) =>
          _IncomeCalculator(ml: widget.ml, crop: name, initial: _plans[crop]),
    );
    if (!mounted || result == null) return;
    setState(() {
      if (result.figures case final figures?) {
        _plans[crop] = figures;
        _selected = crop;
      } else {
        _plans.remove(crop);
        _selected = null;
      }
      _error = null;
    });
    try {
      final ok = await widget.store?.save(_key, {
        for (final entry in _plans.entries)
          entry.key.name: {
            'sales': entry.value.sales,
            'costs': entry.value.costs,
          }
      });
      if (ok != true) throw StateError('Storage unavailable');
    } catch (_) {
      if (mounted) {
        setState(() => _error = widget.ml
            ? 'ഈ സെഷനിൽ മാത്രം ലഭ്യമാണ്'
            : 'Available for this session only');
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final ml = widget.ml;
    final names = {
      CropVideoScene.paddy: ml ? 'നെല്ല്' : 'Paddy',
      CropVideoScene.coconut: ml ? 'തെങ്ങ് / കൊപ്ര' : 'Coconut / copra',
      CropVideoScene.wheat: ml ? 'ഗോതമ്പ്' : 'Wheat',
      CropVideoScene.maize: ml ? 'ചോളം' : 'Maize',
      CropVideoScene.cotton: ml ? 'പരുത്തി' : 'Cotton',
      CropVideoScene.pulses: ml ? 'പയർവർഗങ്ങൾ' : 'Pulses',
    };
    final ranked = _plans.keys.toList()
      ..sort((a, b) => _plans[b]!.net.compareTo(_plans[a]!.net));
    final crop = _selected ?? ranked.firstOrNull ?? widget.initialCrop;
    final plan = _plans[crop];
    final name = names[crop];
    final order = {...ranked, ...names.keys};
    return ClipRRect(
        borderRadius: BorderRadius.circular(24),
        child: Stack(children: [
          Positioned.fill(
              child: CropVideoBackdrop(
                  cropId: crop?.name, cropNameEn: null, isSowed: false)),
          Padding(
              padding: const EdgeInsets.all(20),
              child: DefaultTextStyle(
                style: const TextStyle(
                    color: Colors.white,
                    fontSize: 14,
                    fontWeight: FontWeight.w600),
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Text(
                          ml
                              ? 'വരുമാന പ്ലാൻ · നിങ്ങളുടെ കണക്ക്'
                              : 'Income planner · Your figures',
                          style: const TextStyle(
                              color: Color(0xffccf5e5), fontSize: 13)),
                      const SizedBox(height: 6),
                      Text(
                          name ?? (ml ? 'വിള തിരഞ്ഞെടുക്കുക' : 'Choose a crop'),
                          style: const TextStyle(
                              fontSize: 22, fontWeight: FontWeight.w900)),
                      const SizedBox(height: 10),
                      if (plan != null) ...[
                        Text(_money(plan.net),
                            style: const TextStyle(
                                fontSize: 34, fontWeight: FontWeight.w900)),
                        Text(
                            '${ml ? "അറ്റവരുമാനം" : "Net income"}${_returnLabel(plan.net, plan.costs, ml)}'),
                        const SizedBox(height: 6),
                        Text(
                            '${ml ? "വിൽപ്പന" : "Sales"} ${_money(plan.sales)} · ${ml ? "ചെലവ്" : "Costs"} ${_money(plan.costs)}'),
                      ] else
                        Text(ml
                            ? 'ലാഭം അറിയാൻ മൊത്തം വിൽപ്പനയും ചെലവും നൽകുക.'
                            : 'Enter total sales and costs to see your profit.'),
                      const SizedBox(height: 12),
                      SingleChildScrollView(
                          scrollDirection: Axis.horizontal,
                          child: Row(children: [
                            for (final item in order)
                              Padding(
                                  padding: const EdgeInsets.only(right: 7),
                                  child: ChoiceChip(
                                      selected: item == crop,
                                      showCheckmark: false,
                                      color: WidgetStatePropertyAll(item == crop
                                          ? const Color(0xffffc107)
                                          : Colors.black54),
                                      side: const BorderSide(
                                          color: Colors.white30),
                                      labelStyle: TextStyle(
                                          color: item == crop
                                              ? const Color(0xff143620)
                                              : Colors.white,
                                          fontWeight: FontWeight.bold),
                                      label: Text([
                                        names[item]!,
                                        if (_plans[item] != null)
                                          _money(_plans[item]!.net)
                                      ].join('  ')),
                                      onSelected: (_) =>
                                          setState(() => _selected = item))),
                          ])),
                      if (crop != null)
                        Wrap(spacing: 8, children: [
                          FilledButton.icon(
                              style: FilledButton.styleFrom(
                                  backgroundColor: const Color(0xffffc107),
                                  foregroundColor: const Color(0xff143620)),
                              onPressed: () => _edit(crop, name!),
                              icon: const Icon(Icons.calculate_outlined),
                              label: Text(plan == null
                                  ? (ml
                                      ? 'ലാഭം കണക്കാക്കുക'
                                      : 'Calculate profit')
                                  : (ml ? 'തിരുത്തുക' : 'Edit figures'))),
                          if (plan != null)
                            FilledButton.icon(
                                style: FilledButton.styleFrom(
                                    backgroundColor: Colors.white,
                                    foregroundColor: const Color(0xff143620)),
                                onPressed: () => widget.onRead(ml
                                    ? '$name. നിങ്ങളുടെ കണക്കിൽ അറ്റവരുമാനം ${plan.net / 100} രൂപ.'
                                    : '$name. Your estimated net income is ${plan.net / 100} rupees.'),
                                icon: const Icon(Icons.volume_up_outlined),
                                label: Text(ml ? 'കേൾക്കുക' : 'Listen')),
                        ]),
                      if (_error != null) Text(_error!),
                      if (widget.status != null)
                        Padding(
                            padding: const EdgeInsets.only(top: 12),
                            child: Row(children: [
                              Expanded(
                                  child: Text(widget.status!,
                                      style: const TextStyle(fontSize: 12))),
                              if (widget.onRetry != null)
                                IconButton(
                                    onPressed: widget.onRetry,
                                    tooltip: ml
                                        ? 'വീണ്ടും ശ്രമിക്കുക'
                                        : 'Retry forecast',
                                    icon: const Icon(Icons.refresh,
                                        color: Colors.white)),
                            ])),
                    ]),
              )),
        ]));
  }
}

class _IncomeCalculator extends StatefulWidget {
  const _IncomeCalculator({required this.ml, this.crop, this.initial});
  final _Figures? initial;
  final bool ml;
  final String? crop;

  @override
  State<_IncomeCalculator> createState() => _IncomeCalculatorState();
}

class _IncomeCalculatorState extends State<_IncomeCalculator> {
  static final _amountPattern = RegExp(r'^\d{1,10}(\.\d{0,2})?$');
  late int? sales = widget.initial?.sales;
  late int? costs = widget.initial?.costs;

  Widget _amount(String label, int? initial, ValueChanged<int?> onAmount) {
    return TextFormField(
      initialValue: initial == null ? '' : (initial / 100).toStringAsFixed(2),
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      decoration: InputDecoration(labelText: label, prefixText: '₹ '),
      autovalidateMode: AutovalidateMode.onUserInteraction,
      validator: (value) => _amountPattern.hasMatch(value?.trim() ?? '')
          ? null
          : (widget.ml
              ? 'തുക നൽകുക (ഉദാ. 1500.50)'
              : 'Enter an amount such as 1500.50'),
      onChanged: (value) {
        final parts = value.trim().split('.');
        final valid = _amountPattern.hasMatch(value.trim());
        onAmount(valid
            ? int.parse(parts.first) * 100 +
                (parts.length == 2 ? int.parse(parts.last.padRight(2, '0')) : 0)
            : null);
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final ml = widget.ml;
    final net = sales == null || costs == null ? null : sales! - costs!;
    return SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(
          22, 24, 22, 32 + MediaQuery.viewInsetsOf(context).bottom),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(
            [ml ? 'നിങ്ങളുടെ കണക്ക്' : 'Your figures', widget.crop]
                .whereType<String>()
                .join(' · '),
            style: Theme.of(context).textTheme.titleLarge),
        _amount(ml ? 'മൊത്തം വിൽപ്പന' : 'Total sales', widget.initial?.sales,
            (value) => setState(() => sales = value)),
        _amount(ml ? 'മൊത്തം ചെലവ്' : 'Total costs', widget.initial?.costs,
            (value) => setState(() => costs = value)),
        const SizedBox(height: 20),
        Text(
            net == null
                ? (ml
                    ? 'വിൽപ്പനയും ചെലവും നൽകുക'
                    : 'Enter both amounts in rupees')
                : '${ml ? "അറ്റവരുമാനം" : "Net income"}  ${_money(net)}',
            style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 16),
        FilledButton(
            onPressed: net == null
                ? null
                : () => Navigator.pop(
                    context, (figures: _Figures(sales!, costs!),)),
            child: Text(ml ? 'പ്ലാൻ സൂക്ഷിക്കുക' : 'Save plan')),
        if (widget.initial != null)
          TextButton(
            onPressed: () async {
              final remove = await showDialog<bool>(
                context: context,
                builder: (dialog) => AlertDialog(
                  title: Text(
                      ml ? 'ഈ പ്ലാൻ നീക്കം ചെയ്യണോ?' : 'Remove this plan?'),
                  content: Text(widget.crop ?? ''),
                  actions: [
                    TextButton(
                        onPressed: () => Navigator.pop(dialog, false),
                        child: Text(ml ? 'റദ്ദാക്കുക' : 'Cancel')),
                    TextButton(
                        onPressed: () => Navigator.pop(dialog, true),
                        child: Text(ml ? 'നീക്കം ചെയ്യുക' : 'Remove')),
                  ],
                ),
              );
              if (remove == true && context.mounted) {
                Navigator.pop(context, (figures: null,));
              }
            },
            child: Text(ml ? 'പ്ലാൻ നീക്കം ചെയ്യുക' : 'Remove plan'),
          ),
      ]),
    );
  }
}
