import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../services/api_service.dart';

/// Per round trip. No assumed mileage, labour cost, fuel type or straight-line fallback.
class MarketTripCard extends StatefulWidget {
  final int plotId;
  final Map rates;
  final bool ml;
  final DateTime Function() now;
  const MarketTripCard(
      {super.key,
      required this.plotId,
      required this.rates,
      required this.ml,
      this.now = DateTime.now});

  @override
  State<MarketTripCard> createState() => _MarketTripCardState();
}

class _MarketTripCardState extends State<MarketTripCard> {
  List<Map> routes = [];
  int index = 0;
  bool loading = true;
  String? fuel;
  double? mileage;
  SharedPreferences? prefs;
  String tr(String en, String ml) => widget.ml ? ml : en;
  String get key => 'trip_v1_${widget.plotId}';
  String get today => widget
      .now()
      .toUtc()
      .add(const Duration(hours: 5, minutes: 30))
      .toIso8601String()
      .substring(0, 10);
  String get feeKey => '${key}_${routes[index]["id"]}_driver';
  double? get fee => prefs?.getString('${feeKey}_date') == today
      ? prefs?.getDouble(feeKey)
      : null;
  double? rate(String? type) {
    if (type == null || widget.rates['effective_date'] != today) return null;
    final price = widget.rates['${type}_rate_per_liter'];
    return price is num && price.isFinite && price > 0
        ? price.toDouble()
        : null;
  }

  double? manualPrice;
  String? priceDay;
  double? get price =>
      priceDay == today && manualPrice != null ? manualPrice : rate(fuel);

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load({Map? place}) async {
    setState(() => loading = true);
    try {
      prefs = await SharedPreferences.getInstance();
      final data = await ApiService.requestJson(
          method: 'POST',
          endpoint: '/api/v1/market/trips',
          timeout: const Duration(seconds: 18),
          body: {
            'plot_id': widget.plotId,
            if (place != null) ...{
              'destination_lat': place['latitude'],
              'destination_lon': place['longitude']
            }
          });
      if (!mounted) return;
      final found = (data['routes'] as List).whereType<Map>().toList();
      if (place != null && found.isNotEmpty) {
        found.first['name'] = place['formatted_address'];
      }
      if (found.isEmpty && place != null) throw const FormatException();
      routes = found;
      final last = routes
          .indexWhere((m) => m['id'] == prefs?.getString('${key}_market'));
      index = last < 0 ? 0 : last;
      fuel = prefs?.getString('${key}_fuel');
      mileage = prefs?.getDouble('${key}_kmpl');
    } catch (_) {
      if (mounted && place != null) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
            content: Text(tr(
                'No road route found. Previous selection retained.',
                'റോഡ് വഴി ലഭ്യമല്ല. പഴയ സ്ഥലം നിലനിർത്തി.'))));
      }
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> findPlace() async {
    final chosen = await showModalBottomSheet<Map>(
        context: context,
        isScrollControlled: true,
        builder: (context) => _SellingPlaceSearch(ml: widget.ml));
    if (chosen != null && mounted) await load(place: chosen);
  }

  Future<void> confirmCosts() async {
    final openedOn = today;
    final form = GlobalKey<FormState>();
    String? type = fuel;
    double? kmpl = mileage,
        driver = fee,
        localRate = priceDay == openedOn ? manualPrice : null;
    Widget number(String label, double? value, void Function(double) save,
            {bool allowZero = false}) =>
        TextFormField(
          autovalidateMode: AutovalidateMode.onUserInteraction,
          initialValue: value?.toString(),
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: InputDecoration(labelText: label),
          validator: (s) {
            final v = double.tryParse(s?.trim() ?? '');
            if (v == null || !v.isFinite || v < 0 || (!allowZero && v == 0)) {
              return tr('Check this value', 'തുക പരിശോധിക്കുക');
            }
            return null;
          },
          onSaved: (s) => save(double.parse(s!)),
        );
    final ok = await showDialog<bool>(
        context: context,
        builder: (ctx) => StatefulBuilder(
            builder: (ctx, refresh) => AlertDialog(
                  title: Text(tr('Confirm missing trip details',
                      'യാത്രാ വിവരങ്ങൾ ഉറപ്പാക്കുക')),
                  content: SingleChildScrollView(
                      child: Form(
                          key: form,
                          child: Column(
                              mainAxisSize: MainAxisSize.min,
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(routes[index]['name'].toString()),
                                DropdownButtonFormField<String>(
                                  autovalidateMode:
                                      AutovalidateMode.onUserInteraction,
                                  initialValue: type,
                                  hint: Text(tr('Vehicle fuel', 'ഇന്ധനം')),
                                  items: [
                                    DropdownMenuItem(
                                        value: 'diesel',
                                        child: Text(tr('Diesel', 'ഡീസൽ'))),
                                    DropdownMenuItem(
                                        value: 'petrol',
                                        child: Text(tr('Petrol', 'പെട്രോൾ'))),
                                  ],
                                  onChanged: (s) => refresh(() {
                                    type = s;
                                    localRate = null;
                                  }),
                                  validator: (s) => s == null
                                      ? tr('Choose fuel',
                                          'ഇന്ധനം തിരഞ്ഞെടുക്കുക')
                                      : null,
                                ),
                                if (type != null && rate(type) == null)
                                  KeyedSubtree(
                                      key: ValueKey(type),
                                      child: number(
                                          tr('Today’s pump price ₹/L',
                                              'ഇന്നത്തെ വില ₹/L'),
                                          localRate,
                                          (v) => localRate = v)),
                                number(tr('Vehicle km/L', 'മൈലേജ് km/L'), kmpl,
                                    (v) => kmpl = v),
                                number(tr('Driver fee ₹', 'ഡ്രൈവർ കൂലി ₹'),
                                    driver, (v) => driver = v,
                                    allowZero: true),
                                const SizedBox(height: 8),
                                Text(
                                    tr('Use 0 if driving yourself. Exclude fuel from the fee. Vehicle details are remembered here. Fees expire tonight.',
                                        'സ്വയം ഓടിച്ചാൽ 0 നൽകുക. ഇന്ധനച്ചെലവ് കൂലിയിൽ ചേർക്കരുത്. കൂലി ഇന്നേക്ക് മാത്രം.'),
                                    style: Theme.of(ctx).textTheme.bodySmall),
                              ]))),
                  actions: [
                    TextButton(
                        onPressed: () => Navigator.pop(ctx),
                        child: Text(tr('Cancel', 'റദ്ദാക്കുക'))),
                    FilledButton(
                        onPressed: () {
                          if (today != openedOn) {
                            Navigator.pop(ctx, true);
                          } else if (form.currentState!.validate()) {
                            form.currentState!.save();
                            Navigator.pop(ctx, true);
                          }
                        },
                        child: Text(tr('Calculate', 'കണക്കാക്കുക')))
                  ],
                )));
    if (!mounted || ok != true) return;
    if (today != openedOn) {
      setState(() {
        manualPrice = null;
        priceDay = null;
      });
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(tr(
              'A new day has started. Confirm today’s fuel price and driver fee.',
              'ദിവസം മാറി. ഇന്നത്തെ ഇന്ധനവിലയും ഡ്രൈവർ കൂലിയും ഉറപ്പാക്കുക.'))));
      return;
    }
    final fk = feeKey;
    await prefs!.setString('${key}_fuel', type!);
    await prefs!.setDouble('${key}_kmpl', kmpl!);
    await prefs!.setDouble(fk, driver!);
    await prefs!.setString('${fk}_date', openedOn);
    if (mounted) {
      setState(() {
        fuel = type;
        mileage = kmpl;
        manualPrice = rate(type) == null ? localRate : null;
        priceDay = openedOn;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final route = routes.isEmpty ? null : routes[index];
    final out = route?['outbound_km'] as num?;
    final back = route?['return_km'] as num?;
    final litres =
        out != null && back != null && mileage != null && mileage! > 0
            ? (out + back) / mileage!
            : null;
    final fuelCost = litres != null && price != null ? litres * price! : null;
    final total = fuelCost != null && fee != null ? fuelCost + fee! : null;
    final small = Theme.of(context).textTheme.bodySmall;
    return Card(
        color: Colors.white,
        elevation: 0,
        margin: const EdgeInsets.only(top: 14),
        shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(22),
            side: const BorderSide(color: Colors.black12)),
        child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(children: [
                    const Icon(Icons.local_shipping_outlined,
                        color: Color(0xff216d38)),
                    const SizedBox(width: 8),
                    Expanded(
                        child: Text(
                            tr('Field to market',
                                'കൃഷിയിടത്തിൽ നിന്ന് ചന്തയിലേക്ക്'),
                            style: const TextStyle(
                                fontWeight: FontWeight.w800, fontSize: 17))),
                    IconButton(
                        onPressed: loading ? null : () => load(),
                        icon: const Icon(Icons.refresh),
                        tooltip: tr('Nearby markets', 'അടുത്ത ചന്തകൾ')),
                  ]),
                  if (loading) ...[
                    const LinearProgressIndicator(),
                    Text(tr('Finding road routes…', 'വഴി കണ്ടെത്തുന്നു…')),
                  ] else ...[
                    if (route == null)
                      Text(tr(
                          'No verified road distance. Retry or choose the selling point.',
                          'റോഡ് ദൂരം ലഭ്യമല്ല. വീണ്ടും ശ്രമിക്കുക അല്ലെങ്കിൽ സ്ഥലം തിരഞ്ഞെടുക്കുക.'))
                    else ...[
                      Text(
                          tr('Nearby markets by road. Confirm buyers before travelling.',
                              'റോഡ് ദൂരമനുസരിച്ചുള്ള ചന്തകൾ. പോകുന്നതിനു മുൻപ് വാങ്ങുന്നവരെ ഉറപ്പാക്കുക.'),
                          style: small),
                      DropdownButton<int>(
                          value: index,
                          isExpanded: true,
                          items: [
                            for (var i = 0; i < routes.length; i++)
                              DropdownMenuItem(
                                  value: i,
                                  child: Text(routes[i]['name'].toString(),
                                      overflow: TextOverflow.ellipsis))
                          ],
                          onChanged: (i) {
                            if (i != null) {
                              setState(() => index = i);
                              prefs?.setString(
                                  '${key}_market', routes[i]['id'].toString());
                            }
                          }),
                      Text(
                          '${tr("Out", "പോകാൻ")} ${out!.toStringAsFixed(2)} km  ·  ${tr("Back", "തിരികെ")} ${back!.toStringAsFixed(2)} km'),
                      Text(
                          '${tr("Road access at field", "കൃഷിയിടത്തിൽ നിന്ന് റോഡിലേക്ക്")} ~${route["field_access_m"]} m',
                          style: small),
                      if (fuelCost != null)
                        Text(
                            '${fuel == "diesel" ? tr("Diesel", "ഡീസൽ") : tr("Petrol", "പെട്രോൾ")} ${litres!.toStringAsFixed(2)} L × ₹${price!.toStringAsFixed(2)} ≈ ₹${fuelCost.toStringAsFixed(2)}'),
                      if (fee != null)
                        Text(
                            '${tr("Driver", "ഡ്രൈവർ")} ₹${fee!.toStringAsFixed(2)}'),
                      if (total != null) ...[
                        Text(
                            '₹${total.toStringAsFixed(2)} / ${tr("round trip", "ഒരു യാത്ര")}',
                            style: const TextStyle(
                                fontSize: 22,
                                fontWeight: FontWeight.bold,
                                color: Color(0xff195d31))),
                        Text(
                            tr('Fuel + driver only. Tolls and loading excluded.',
                                'ഇന്ധനവും കൂലിയും മാത്രം. ചുമട്ടുകൂലിയും ടോളും പുറമേ.'),
                            style: small)
                      ] else
                        Text(tr(
                            'To estimate this trip, confirm the vehicle and driver charge.',
                            'ചെലവ് അറിയാൻ വാഹനവും കൂലിയും ഉറപ്പാക്കുക.')),
                      FilledButton.tonal(
                          onPressed: confirmCosts,
                          child: Text(total == null
                              ? tr('Confirm trip costs',
                                  'യാത്രാച്ചെലവ് ഉറപ്പാക്കുക')
                              : tr('Edit costs', 'ചെലവ് മാറ്റുക'))),
                    ],
                    TextButton.icon(
                        onPressed: findPlace,
                        icon: const Icon(Icons.location_on_outlined),
                        label: Text(tr(
                            'Another selling point', 'മറ്റൊരു വിൽപ്പന സ്ഥലം'))),
                  ],
                  Text('© OpenStreetMap contributors · Photon · OSRM',
                      style: small),
                ])));
  }
}

class _SellingPlaceSearch extends StatefulWidget {
  final bool ml;
  const _SellingPlaceSearch({required this.ml});
  @override
  State<_SellingPlaceSearch> createState() => _SellingPlaceSearchState();
}

class _SellingPlaceSearchState extends State<_SellingPlaceSearch> {
  List<Map>? matches;
  bool busy = false;
  Future<void> search(String q) async {
    if (busy || q.trim().length < 2) return;
    setState(() => busy = true);
    try {
      matches = await ApiService.searchPlaces(q.trim());
    } catch (_) {
      matches = [];
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => SafeArea(
      child: Padding(
          padding: EdgeInsets.fromLTRB(
              18, 16, 18, MediaQuery.viewInsetsOf(context).bottom + 16),
          child: SingleChildScrollView(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(
                autofocus: true,
                decoration: InputDecoration(
                    labelText: widget.ml
                        ? 'വിൽപ്പന സ്ഥലം'
                        : 'Selling point or address',
                    prefixIcon: const Icon(Icons.search)),
                textInputAction: TextInputAction.search,
                onSubmitted: search),
            if (busy)
              const LinearProgressIndicator()
            else if (matches?.isEmpty == true)
              Text(widget.ml
                  ? 'സ്ഥലം ലഭ്യമല്ല'
                  : 'No result. Try a more specific address.')
            else
              for (final m in matches ?? const <Map>[])
                ListTile(
                    title: Text(m['formatted_address'].toString()),
                    onTap: () => Navigator.pop(context, m)),
          ]))));
}
