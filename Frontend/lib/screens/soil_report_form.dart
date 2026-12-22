import 'package:flutter/material.dart';
import '../services/api_service.dart';
import '../services/soil_service.dart';

class SoilReportForm extends StatefulWidget {
  final int profileId;
  final Map<int, String> plots;
  final int? initialPlotId;
  final bool ml;
  const SoilReportForm(
      {super.key,
      required this.profileId,
      required this.plots,
      this.initialPlotId,
      required this.ml});

  @override
  State<SoilReportForm> createState() => _SoilReportFormState();
}

class _SoilReportFormState extends State<SoilReportForm> {
  final form = GlobalKey<FormState>();
  final values = <String, String>{};
  late int? plot = widget.plots.containsKey(widget.initialPlotId)
      ? widget.initialPlotId
      : null;
  bool saving = false;
  String? error;
  String t(String en, String ml) => widget.ml ? ml : en;

  DateTime get today {
    final now =
        DateTime.now().toUtc().add(const Duration(hours: 5, minutes: 30));
    return DateTime.utc(now.year, now.month, now.day);
  }

  DateTime? parseDate(String text) {
    final match =
        RegExp(r'^(\d{2})[./-]?(\d{2})[./-]?(\d{4})$').firstMatch(text);
    if (match == null) return null;
    final day = int.parse(match[1]!);
    final month = int.parse(match[2]!);
    final year = int.parse(match[3]!);
    final date = DateTime.utc(year, month, day);
    if (year < 1000 ||
        date.month != month ||
        date.day != day ||
        date.isAfter(today)) {
      return null;
    }
    return date;
  }

  Widget field(String key, String label,
          {int? limit, int? max, bool requiredValue = false}) =>
      Padding(
          padding: const EdgeInsets.only(bottom: 16),
          child: TextFormField(
            key: ValueKey(key),
            decoration: InputDecoration(
                label: Text(label),
                border: const OutlineInputBorder(),
                errorMaxLines: 5),
            maxLength: limit,
            keyboardType: key == 'date'
                ? TextInputType.datetime
                : max == null
                    ? TextInputType.text
                    : const TextInputType.numberWithOptions(decimal: true),
            onChanged: (v) => values[key] = v.trim(),
            validator: (v) {
              final text = v?.trim() ?? '';
              if (text.isEmpty) {
                return requiredValue
                    ? t('Copy this from the report.',
                        'റിപ്പോർട്ടിൽ നിന്ന് പൂരിപ്പിക്കുക.')
                    : null;
              }
              if (key == 'date' && parseDate(text) == null) {
                return t('Use DD/MM/YYYY, today or earlier.',
                    'ദിവസം/മാസം/വർഷം നൽകുക. ഭാവി തീയതി പാടില്ല.');
              }
              if (max != null) {
                final value = double.tryParse(text);
                if (value == null ||
                    !value.isFinite ||
                    value < 0 ||
                    value > max) {
                  return t('Enter a number from 0 to $max.',
                      '0 മുതൽ $max വരെ സംഖ്യ നൽകുക.');
                }
                final day = parseDate(values['date'] ?? '');
                if (key == 'clay' &&
                    day != null &&
                    today.difference(day).inDays > 365) {
                  return t(
                      'Clay needs a report from the last 365 days. Leave clay blank for older reports.',
                      'കളിമണ്ണിന്റെ അളവിന് 365 ദിവസത്തിനുള്ളിലെ റിപ്പോർട്ട് വേണം. പഴയതാണെങ്കിൽ ഈ ഭാഗം ഒഴിച്ചിടുക.');
                }
              }
              return null;
            },
          ));

  Widget nutrient(String key, String label) => DropdownButtonFormField<String>(
        isExpanded: true,
        itemHeight: null,
        decoration: InputDecoration(labelText: label),
        initialValue: '',
        items: [
          for (final e in {
            '': t('Not listed', 'നൽകിയിട്ടില്ല'),
            'LOW': t('Low', 'കുറവ്'),
            'MEDIUM': t('Medium', 'ഇടത്തരം'),
            'HIGH': t('High', 'കൂടുതൽ')
          }.entries)
            DropdownMenuItem(value: e.key, child: Text(e.value)),
        ],
        onChanged: (v) {
          if (v == null || v.isEmpty) {
            values.remove(key);
          } else {
            values[key] = v;
          }
        },
      );

  Future<void> submit() async {
    if (saving || !form.currentState!.validate()) return;
    setState(() {
      saving = true;
      error = null;
    });
    try {
      final result = await SoilService.submitReport(
          profileId: widget.profileId,
          plotId: plot!,
          lab: values['lab']!,
          issueDate:
              parseDate(values['date']!)!.toIso8601String().split('T').first,
          ph: double.parse(values['ph']!),
          organicCarbon: double.tryParse(values['carbon'] ?? ''),
          clay: double.tryParse(values['clay'] ?? ''),
          number: values['number'],
          nitrogen: values['n'],
          phosphorus: values['p'],
          potassium: values['k']);
      if (mounted) Navigator.of(context).pop(result);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        saving = false;
        error = switch (e is ApiException ? e.statusCode : null) {
          401 || 403 => t('Sign in again before saving.',
              'സേവ് ചെയ്യാൻ വീണ്ടും പ്രവേശിക്കുക.'),
          404 => t('Check that this plot is still saved.',
              'ഈ കൃഷിയിടം ഇപ്പോഴും പട്ടികയിൽ ഉണ്ടോ എന്ന് നോക്കുക.'),
          422 || 400 => t('Check the report date, units and values.',
              'റിപ്പോർട്ടിലെ തീയതിയും യൂണിറ്റുകളും അളവുകളും പരിശോധിക്കുക.'),
          _ => t(
              'Could not confirm the save. Check your connection and saved reports before trying again.',
              'സേവ് ആയോ എന്ന് ഉറപ്പില്ല. വീണ്ടും ശ്രമിക്കുന്നതിന് മുമ്പ് ഇന്റർനെറ്റും സേവ് ചെയ്ത റിപ്പോർട്ടുകളും പരിശോധിക്കുക.'),
        };
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
        canPop: !saving,
        child: Scaffold(
          appBar: AppBar(title: Text(t('Soil test', 'മണ്ണ് പരിശോധന'))),
          body: SafeArea(
              child: SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: AbsorbPointer(
                absorbing: saving,
                child: Form(
                    key: form,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(t(
                            'Copy the results from the lab report for this plot.',
                            'ഈ കൃഷിയിടത്തിലെ മണ്ണ് പരിശോധനാ റിപ്പോർട്ടിൽ നിന്നുള്ള വിവരങ്ങൾ നൽകുക.')),
                        DropdownButtonFormField<int>(
                            isExpanded: true,
                            itemHeight: null,
                            initialValue: plot,
                            decoration: InputDecoration(
                                labelText: t('Saved plot', 'കൃഷിയിടം')),
                            items: [
                              for (final e in widget.plots.entries)
                                if (e.key > 0)
                                  DropdownMenuItem(
                                      value: e.key, child: Text(e.value))
                            ],
                            onChanged: (id) => plot = id,
                            validator: (id) => id == null ||
                                    id <= 0 ||
                                    !widget.plots.containsKey(id)
                                ? t('Choose a plot', 'കൃഷിയിടം തിരഞ്ഞെടുക്കുക')
                                : null),
                        const SizedBox(height: 20),
                        field('lab', t('Lab name', 'ലാബിന്റെ പേര്'),
                            limit: 100, requiredValue: true),
                        Text(t('Report date · DD/MM/YYYY',
                            'റിപ്പോർട്ട് തീയതി · ദിവസം/മാസം/വർഷം')),
                        const SizedBox(height: 8),
                        field('date', 'DD/MM/YYYY', requiredValue: true),
                        field('ph', 'pH (0–14)', max: 14, requiredValue: true),
                        Text(t(
                            'Optional. Leave missing results blank. Use percentages only where shown.',
                            'ഓപ്ഷണൽ. റിപ്പോർട്ടിൽ ഇല്ലാത്തവ ഒഴിച്ചിടുക. ശതമാനം ചോദിച്ചിടത്ത് അതു മാത്രം നൽകുക.')),
                        const SizedBox(height: 18),
                        field('clay', t('Clay (%)', 'കളിമണ്ണ് (%)'), max: 100),
                        field(
                            'carbon', t('Organic carbon (%)', 'ജൈവ കാർബൺ (%)'),
                            max: 100),
                        field('number',
                            t('Soil card number', 'മണ്ണ് കാർഡ് നമ്പർ'),
                            limit: 50),
                        Text(t('Use only the levels printed on the report.',
                            'റിപ്പോർട്ടിൽ നൽകിയ നില മാത്രം തിരഞ്ഞെടുക്കുക.')),
                        nutrient('n', t('Nitrogen (N)', 'നൈട്രജൻ (N)')),
                        nutrient('p', t('Phosphorus (P)', 'ഫോസ്ഫറസ് (P)')),
                        nutrient('k', t('Potassium (K)', 'പൊട്ടാസ്യം (K)')),
                        const SizedBox(height: 20),
                        if (error != null)
                          Semantics(
                              liveRegion: true,
                              child: Text(error!,
                                  style: TextStyle(
                                      color: Theme.of(context)
                                          .colorScheme
                                          .error))),
                        FilledButton(
                            onPressed: saving ? null : submit,
                            child: Text(saving
                                ? t('Saving…', 'സേവ് ചെയ്യുന്നു…')
                                : t('Save report',
                                    'റിപ്പോർട്ട് സേവ് ചെയ്യുക'))),
                      ],
                    ))),
          )),
        ));
  }
}
