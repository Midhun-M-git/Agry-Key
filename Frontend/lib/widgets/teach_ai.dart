import 'package:flutter/material.dart';
import '../services/api_service.dart';
import '../services/planting_cycle.dart';
import '../services/farm_store.dart';

class TeachAI extends StatefulWidget {
  final int plotId;
  final bool ml;
  final String? planted;
  final Future<void> Function()? onCompleted;
  const TeachAI(
      {super.key,
      required this.plotId,
      required this.ml,
      this.planted,
      this.onCompleted});
  @override
  State<TeachAI> createState() => _TeachAIState();
}

class _TeachAIState extends State<TeachAI> {
  final kg = TextEditingController();
  bool saving = false;
  bool complete = false;
  String? crop;
  String? error;
  DateTime day = DateTime.now();
  List<Map> options = [];
  FarmStore? store;
  String tr(String en, String ml) => widget.ml ? ml : en;
  @override
  void initState() {
    super.initState();
    crop = widget.planted;
    load();
  }

  @override
  void dispose() {
    kg.dispose();
    super.dispose();
  }

  Future<void> load() async {
    store = await FarmStore.open();
    final key = 'catalog_${widget.plotId}';
    if (!mounted) return;
    void show(Map? data) {
      if (!mounted || data == null) return;
      setState(() {
        options = (data['crops'] as List).whereType<Map>().toList();
        crop = options
            .where((e) => sameCrop(crop ?? widget.planted, e['id'].toString(),
                e['name'].toString()))
            .firstOrNull?['id']
            ?.toString();
      });
    }

    show(store?.read(key));
    try {
      final fresh = await ApiService.requestJson(
          method: 'GET', endpoint: '/api/v1/learning/status/${widget.plotId}');
      await store?.save(key, fresh);
      show(fresh);
    } catch (_) {
      if (mounted && options.isEmpty) {
        setState(() => error = tr(
            'Connect once to load crops.', 'വിളകൾ കാണാൻ ഒരിക്കൽ നെറ്റ് വേണം.'));
      }
    }
  }

  Future<void> save() async {
    final weight = double.tryParse(kg.text.trim());
    if (weight == null ||
        !weight.isFinite ||
        weight < 0 ||
        crop == null ||
        store == null) {
      setState(() =>
          error = tr('Check crop and weight.', 'വിളയും തൂക്കവും നോക്കൂ.'));
      return;
    }
    setState(() => saving = true);
    try {
      final sent = await store!.submit(
          widget.plotId, crop!, day.toIso8601String().substring(0, 10), weight);
      if (complete) await widget.onCompleted?.call();
      if (mounted) {
        Navigator.pop(
            context,
            sent
                ? tr('Harvest saved', 'വിളവ് ചേർത്തു')
                : tr('Saved here. Will send when online.',
                    'ഫോണിൽ സൂക്ഷിച്ചു. നെറ്റ് വരുമ്പോൾ അയക്കും.'));
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          saving = false;
          error = tr('Could not send. Check the plot and date.',
              'സ്ഥലവും തീയതിയും നോക്കൂ.');
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final model = options.where((c) => c['id'] == crop).firstOrNull?['model'];
    return SafeArea(
        child: SingleChildScrollView(
            padding: EdgeInsets.fromLTRB(
                20, 20, 20, MediaQuery.viewInsetsOf(context).bottom + 24),
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(tr('Teach AI', 'വിളവ് പറയൂ'),
                      style: Theme.of(context).textTheme.titleLarge),
                  Text(tr(
                      'What did you harvest from this whole plot? Use actual weight only.',
                      'ഈ സ്ഥലത്ത് ആകെ എത്ര കിട്ടി? ശരിക്കും കിട്ടിയ തൂക്കം മാത്രം പറയൂ.')),
                  if (options.isEmpty && error == null)
                    const LinearProgressIndicator(),
                  if (store != null &&
                      store!.prefs
                          .getKeys()
                          .any((key) => key.startsWith(store!.key('review_'))))
                    const Text(
                        'A saved harvest needs review. Check the plot, date and weight before submitting again.'),
                  if (store?.pending.isNotEmpty == true)
                    Text(tr('Saved harvests waiting to send',
                        'അയക്കാൻ ബാക്കിയുണ്ട്')),
                  const SizedBox(height: 14),
                  if (widget.planted != null &&
                      crop == null &&
                      options.isNotEmpty)
                    Text(tr(
                        'This crop is outside the harvest catalogue. You can finish the cycle on the dashboard.',
                        'ഈ വിള പട്ടികയിൽ ഇല്ല. ഡാഷ്ബോർഡിൽ വിളവെടുപ്പ് പൂർത്തിയാക്കാം.'))
                  else
                    DropdownButtonFormField<String>(
                        key: ValueKey(crop),
                        initialValue: options.isEmpty ? null : crop,
                        isExpanded: true,
                        hint: Text(tr('Which crop?', 'ഏത് വിള?')),
                        items: [
                          for (final c in options)
                            DropdownMenuItem(
                                value: c['id'].toString(),
                                child: Text(widget.ml
                                    ? const {
                                          'paddy': 'നെല്ല്',
                                          'banana': 'വാഴ',
                                          'tapioca': 'മരച്ചീനി',
                                          'ginger': 'ഇഞ്ചി',
                                          'groundnut': 'നിലക്കടല',
                                          'coconut': 'തേങ്ങ',
                                          'vegetables': 'പച്ചക്കറി'
                                        }[c['id']] ??
                                        c['name']
                                    : c['name']))
                        ],
                        onChanged:
                            saving || (widget.planted != null && crop != null)
                                ? null
                                : (v) => setState(() => crop = v)),
                  CheckboxListTile(
                      value: complete,
                      onChanged: saving
                          ? null
                          : (v) => setState(() => complete = v ?? false),
                      title: Text(tr('Final harvest — suggest the next crop',
                          'അവസാന വിളവെടുപ്പ് — അടുത്ത വിള നിർദേശിക്കുക'))),
                  if (model != null)
                    Text(
                        '${tr("Harvests learned", "പഠിച്ച വിളവുകൾ")} · ${model["n"]}'),
                  TextButton.icon(
                      icon: const Icon(Icons.calendar_today),
                      label: Text(day.toIso8601String().substring(0, 10)),
                      onPressed: () async {
                        final chosen = await showDatePicker(
                            context: context,
                            initialDate: day,
                            firstDate: DateTime(1900),
                            lastDate: DateTime.now());
                        if (chosen != null && mounted) {
                          setState(() => day = chosen);
                        }
                      }),
                  TextField(
                      controller: kg,
                      keyboardType:
                          const TextInputType.numberWithOptions(decimal: true),
                      decoration: InputDecoration(
                          labelText: tr('Harvest in kg', 'എത്ര കിലോ?'))),
                  if (error != null)
                    Text(error!,
                        style: TextStyle(
                            color: Theme.of(context).colorScheme.error)),
                  const SizedBox(height: 12),
                  FilledButton(
                      onPressed: saving || options.isEmpty || crop == null
                          ? null
                          : save,
                      child: Text(saving
                          ? '…'
                          : tr('Confirm actual harvest', 'ശരി, ചേർക്കാം'))),
                ])));
  }
}
