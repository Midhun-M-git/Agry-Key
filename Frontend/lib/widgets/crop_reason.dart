import 'package:flutter/material.dart';
import '../utils/decision_evidence_utils.dart';

/// Personal planning inputs stay local and never alter the verified ranking.
class CropReason extends StatefulWidget {
  const CropReason(
      {super.key,
      required this.name,
      required this.id,
      required this.status,
      this.item = const {},
      this.best = false,
      this.ml = false,
      this.planningMargin,
      this.acres});
  final String name, id;
  final Map status, item;
  final bool best, ml;
  final num? acres, planningMargin;
  @override
  State<CropReason> createState() => _CropReasonState();
}

class _CropReasonState extends State<CropReason> {
  bool byWeight = false;
  final values = <String, double?>{};
  String t(String en, String ml) => widget.ml ? ml : en;
  String money(num n) => '₹${n.toStringAsFixed(2)}';
  Widget field(String key, String label,
      {num? initial, bool zero = false, bool integer = false}) {
    return Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: TextFormField(
            key: PageStorageKey<String>(key),
            initialValue: initial?.toString(),
            keyboardType: TextInputType.numberWithOptions(decimal: !integer),
            decoration: InputDecoration(
                labelText: label,
                floatingLabelBehavior: FloatingLabelBehavior.always),
            autovalidateMode: AutovalidateMode.onUserInteraction,
            validator: (text) => text != null &&
                    text.isNotEmpty &&
                    values.containsKey(key) &&
                    values[key] == null
                ? t('Check this amount', 'തുക പരിശോധിക്കുക')
                : null,
            onChanged: (text) {
              final v = double.tryParse(text.trim());
              setState(() => values[key] = v != null &&
                      v.isFinite &&
                      v <= 10000000 &&
                      (zero ? v >= 0 : v > 0) &&
                      (!integer || v == v.round())
                  ? v
                  : null);
            }));
  }

  @override
  Widget build(BuildContext context) {
    final item = widget.item;
    final name = widget.name;
    final verified = isVerifiedFinancialScenario(item);
    final telemetry = widget.status['telemetry'] as Map? ?? const {};
    final facts = telemetry['crop_outlook']?[widget.id] as Map? ?? const {};
    final area = widget.acres ?? telemetry['area_acres'] as num?;
    final net = item['expected_net_profit_inr'];
    final investment = item['investment_requirement_inr'];
    final included = item['included_transport_inr'];
    final distance = item['market_distance_km'];
    final fuel = widget.status['fuel'];
    final price = fuel is Map &&
            fuel['status'] == 'AVAILABLE' &&
            fuel['effective_date'] != null &&
            fuel['effective_date'] == facts['as_of']
        ? fuel['petrol_rate_per_liter']
        : null;
    final rate = price is num && price > 0 && price.isFinite ? price : null;
    final petrol = values.containsKey('price') ? values['price'] : rate;
    final km = values['km'],
        mileage = values['mileage'],
        driver = values['driver'],
        trips = values['trips'];
    final dose = values['dose'];
    final total = facts['other_plot_reports'],
        matching = facts['matching_plot_reports'];
    final days = facts['forecast_days'],
        ok = facts['temperature_days_in_range'];
    final district = facts['district'];
    final lines = <String>[];
    final costs = item['total_cultivation_cost_inr'];
    final harvest = values['harvest'], pricePerKg = values['perKg'];
    final sales = !byWeight
        ? values['sales']
        : harvest == null || pricePerKg == null
            ? null
            : harvest * pricePerKg;
    final expenses = values['expenses'];
    final num? profit = verified && net is num
        ? net
        : sales != null && expenses != null
            ? sales - expenses
            : null;
    String outcome(num value) => value == 0
        ? t('Break-even', 'ലാഭമോ നഷ്ടമോ ഇല്ല')
        : value < 0
            ? t('Net loss', 'അറ്റനഷ്ടം')
            : t('Net profit', 'അറ്റലാഭം');
    if (verified && net is num) {
      final why = item['explanation']?.toString().trim() ?? '';
      if (widget.best && net > 0) {
        lines.add(t(
            'The best crop to grow is $name because it ranks first among the verified options for this plot.',
            'പരിശോധിച്ച വിളകളിൽ ഈ കൃഷിയിടത്തിന് ഏറ്റവും അനുയോജ്യം $name ആണ്.'));
      } else {
        lines.add(t('This estimate covers the whole plot of $name.',
            '$name കൃഷിയുടെ ആകെ കണക്കാണിത്.'));
      }
      final low = item['conservative_return_inr'];
      final high = item['optimistic_return_inr'];
      if (low is num &&
          high is num &&
          low.isFinite &&
          high.isFinite &&
          low <= net &&
          net <= high) {
        lines.add(t(
            'Possible outcomes range from ${outcome(low).toLowerCase()} ${money(low.abs())} to ${outcome(high).toLowerCase()} ${money(high.abs())}.',
            'സാധ്യതകൾ ${outcome(low)} ${money(low.abs())} മുതൽ ${outcome(high)} ${money(high.abs())} വരെ.'));
      }
      if (why.isNotEmpty) lines.add(why);
      if (investment is num) {
        lines.add(t('Cultivation costs about ${money(investment)}.',
            'കൃഷിച്ചെലവ് ഏകദേശം ${money(investment)}.'));
        if (included is num) {
          lines.add(t('This already includes ${money(included)} for transport.',
              'ഇതിൽ യാത്രാച്ചെലവ് ${money(included)} ഉൾപ്പെടുന്നു.'));
        }
      } else {
        lines.add(t(
            'Total costs are ${money(item['total_cultivation_cost_inr'])}.',
            'ആകെ ചെലവ് ${money(item['total_cultivation_cost_inr'])}.'));
      }
    } else {
      lines.add(t(
          '$name is a seasonal option. Cultivation costs remain unverified.',
          '$name ഈ സീസണിൽ പരിഗണിക്കാം. കൃഷിച്ചെലവ് സ്ഥിരീകരിച്ചിട്ടില്ല.'));
    }
    if (distance is num) {
      lines.add(t('The market reference distance is $distance km',
              'വിപണിയിലേക്കുള്ള സൂചനാ ദൂരം $distance കി.മീ') +
          (item['market_distance_source'] == null
              ? '.'
              : ' (${item['market_distance_source']}).'));
    }
    final tripStart = lines.length;
    if (km != null &&
        mileage != null &&
        driver != null &&
        trips != null &&
        petrol != null) {
      final fuelCost = 2 * km * trips / mileage * petrol;
      final pay = driver * trips;
      lines.add(t(
          'For ${trips.toInt()} round trips of $km km each way, petrol costs ${money(fuelCost)} and the driver costs ${money(pay)}, totalling ${money(fuelCost + pay)}. This separate estimate does not change the ranking.',
          '$km കി.മീ വീതം ${trips.toInt()} മടക്കയാത്രകൾക്ക് പെട്രോൾ ${money(fuelCost)}, ഡ്രൈവർ ${money(pay)}, ആകെ ${money(fuelCost + pay)}. റാങ്കിൽ മാറ്റമില്ല.'));
      if (!verified && widget.planningMargin != null) {
        final left = widget.planningMargin! - fuelCost - pay;
        lines.add(t(
            'If these trips are additional, the estimated balance after transport is ${money(left)} before other excluded costs.',
            'ഈ യാത്രകൾ അധികമാണെങ്കിൽ യാത്രച്ചെലവ് കഴിഞ്ഞുള്ള ഏകദേശ ബാക്കി ${money(left)}. മറ്റ് അധിക ചെലവുകൾ ഇതിൽ നിന്ന് കുറയ്ക്കണം.'));
      }
      if (verified &&
          net is num &&
          included is num &&
          included >= 0 &&
          included <= costs) {
        final adjusted = net + included - fuelCost - pay;
        lines.add(t(
            'Replacing the included transport allowance with just petrol and driver charges would give a ${outcome(adjusted).toLowerCase()} of ${money(adjusted.abs())}.',
            'യാത്രാച്ചെലവിന് പകരം പെട്രോളും ഡ്രൈവർ ചെലവും മാത്രം ചേർത്താൽ ${outcome(adjusted)} ${money(adjusted.abs())}.'));
      }
    } else {
      lines.add(t(
          'Enter trip details below to estimate petrol and driver costs.',
          'പെട്രോൾ, ഡ്രൈവർ ചെലവ് കണക്കാക്കാൻ യാത്രാവിവരം ചേർക്കുക.'));
    }
    if (dose != null && area != null && area > 0) {
      final kg = (dose * area).toStringAsFixed(2);
      lines.add(t(
          'At your soil-test rate of $dose kg per acre, this plot needs $kg kg of that fertilizer.',
          'ഏക്കറിന് $dose കിലോ എന്ന നിരക്കിൽ $kg കിലോ വളം വേണം.'));
    } else {
      lines.add(t(
          'Fertilizer quantity depends on a soil-test recommendation for $name.',
          '$name വിളയ്ക്കുള്ള വളത്തിന്റെ അളവിന് മണ്ണുപരിശോധനാ നിർദേശം വേണം.'));
    }
    final tripLines = lines.sublist(tripStart);
    if (!verified) lines.removeRange(tripStart, lines.length);
    if (total is int && total > 0 && matching is int) {
      lines.add(t(
          'Of $total other confirmed plots reporting a recognized crop in $district in the past 90 days, $matching reported $name.',
          '$district ജില്ലയിൽ കഴിഞ്ഞ 90 ദിവസങ്ങളിൽ വിള രേഖപ്പെടുത്തിയ മറ്റ് $total കൃഷിയിടങ്ങളിൽ $matching എണ്ണത്തിൽ $name രേഖപ്പെടുത്തി.'));
    } else {
      lines.add(t('Local planting activity is unknown.',
          'പ്രദേശത്തെ നടീൽ വിവരങ്ങൾ ലഭ്യമല്ല.'));
    }
    if (days is int && days > 0 && ok is int) {
      lines.add(t(
          'From ${facts['as_of']}, forecast temperatures in $district stay within the crop range on $ok of $days days.',
          '${facts['as_of']} മുതൽ $district ജില്ലയിൽ $days ദിവസങ്ങളിൽ $ok ദിവസം താപനില വിളയുടെ പരിധിയിലാണ്.'));
    } else {
      lines.add(t('No recent local forecast is available.',
          'പുതിയ പ്രാദേശിക കാലാവസ്ഥാ പ്രവചനം ലഭ്യമല്ല.'));
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (profit != null) ...[
        Text(verified
            ? t('Estimated for this plot', 'ഈ കൃഷിയിടത്തിലെ പ്രതീക്ഷിത തുക')
            : t('Your estimate from entered figures',
                'നിങ്ങൾ നൽകിയ കണക്കനുസരിച്ച്')),
        Text('${outcome(profit)}  ${money(profit.abs())}',
            style: TextStyle(
                fontSize: 20,
                fontWeight: FontWeight.bold,
                color: profit < 0
                    ? const Color(0xff942d18)
                    : const Color(0xff164830))),
        Text(t(
            'Sales ${money(verified ? profit + costs : sales!)} − total costs ${money(verified ? costs : expenses!)}',
            'വിൽപ്പന ${money(verified ? profit + costs : sales!)} − ആകെ ചെലവ് ${money(verified ? costs : expenses!)}')),
        const SizedBox(height: 8),
      ],
      if (verified)
        Text(lines.join(' '),
            style: const TextStyle(height: 1.45, color: Color(0xff163e2a))),
      if (!verified)
        ExpansionTile(
            key: PageStorageKey('profit-${widget.id}'),
            tilePadding: EdgeInsets.zero,
            maintainState: true,
            title: Text(t('Calculate possible profit', 'ലാഭം കണക്കാക്കുക')),
            children: [
              Text(t(
                  'Use whole-plot figures for one crop cycle. Include transport once in total costs.',
                  'ഒരു വിളക്കാലത്തെ ആകെ തുക നൽകുക. യാത്രാച്ചെലവ് ഒരിക്കൽ മാത്രം ഉൾപ്പെടുത്തുക.')),
              SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(t('Use harvest and selling price',
                      'വിളവും വിൽപ്പനവിലയും ഉപയോഗിക്കുക')),
                  value: byWeight,
                  onChanged: (v) => setState(() {
                        byWeight = v;
                        values.remove('sales');
                        values.remove('harvest');
                        values.remove('perKg');
                      })),
              if (byWeight) ...[
                field('harvest',
                    t('Harvest for sale (kg)', 'വിൽക്കാവുന്ന വിളവ് (കിലോ)'),
                    zero: true),
                field(
                    'perKg', t('Selling price (₹/kg)', 'വിൽപ്പന വില (₹/കിലോ)'),
                    zero: true),
                if (sales != null)
                  Text(t('Expected sales ${money(sales)}',
                      'പ്രതീക്ഷിക്കുന്ന വിൽപ്പന ${money(sales)}')),
              ] else
                field('sales',
                    t('Expected sales (₹)', 'പ്രതീക്ഷിക്കുന്ന വിൽപ്പന (₹)'),
                    zero: true),
              field('expenses',
                  t('All costs including transport (₹)', 'ആകെ ചെലവ് (₹)'),
                  zero: true),
            ]),
      if (!verified)
        Text(lines.join(' '),
            style: const TextStyle(height: 1.45, color: Color(0xff163e2a))),
      ExpansionTile(
          key: PageStorageKey('trip-${widget.id}'),
          tilePadding: EdgeInsets.zero,
          maintainState: true,
          title: Text(t('Estimate transport and fertilizer',
              'യാത്രയും വളവും കണക്കാക്കുക')),
          children: [
            if (!verified) Text(tripLines.join(' ')),
            field(
                'km',
                t('One-way market distance (km)',
                    'വിപണിയിലേക്കുള്ള ദൂരം (കി.മീ)')),
            field('trips', t('Round trips', 'യാത്രകളുടെ എണ്ണം'), integer: true),
            field('mileage',
                t('Vehicle mileage (km/L)', 'മൈലേജ് (കി.മീ/ലിറ്റർ)')),
            field('price', t('Petrol (₹/L)', 'പെട്രോൾ (₹/ലിറ്റർ)'),
                initial: rate),
            field('driver', t('Driver per round trip (₹)', 'ഡ്രൈവർ ചെലവ് (₹)'),
                zero: true),
            if (area != null && area > 0)
              field('dose',
                  t('Soil-test fertilizer rate (kg/acre)', 'വളം (കിലോ/ഏക്കർ)'),
                  zero: true)
            else
              Text(t('Confirm plot area to calculate fertilizer.',
                  'കൃഷിസ്ഥലത്തിന്റെ വിസ്തീർണം സ്ഥിരീകരിക്കുക.')),
          ]),
    ]);
  }
}
