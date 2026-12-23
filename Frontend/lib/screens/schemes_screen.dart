import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/app_state.dart';
import '../l10n/app_localizations.dart';
import '../models/scheme.dart';
import '../services/schemes_service.dart';
import 'package:url_launcher/url_launcher.dart';
import '../services/tts_service.dart';
import '../widgets/loading_widget.dart';
import '../widgets/scheme_card.dart';

class SchemesScreen extends ConsumerStatefulWidget {
  const SchemesScreen({super.key});

  @override
  ConsumerState<SchemesScreen> createState() => _SchemesScreenState();
}

class _SchemesScreenState extends ConsumerState<SchemesScreen> {
  List<GovernmentScheme> _schemes = [];
  bool _isLoading = true;
  String? _errorMessage;
  String? _selectedSector;

  @override
  void initState() {
    super.initState();
    _loadSchemes();
  }

  int _request = 0;
  Future<void> _loadSchemes() async {
    final request = ++_request;
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final list = await SchemesService.fetchSchemes(
        state: AppState.userState.isNotEmpty ? AppState.userState : null,
        sector: _selectedSector,
        onCached: (items) {
          if (mounted && request == _request) {
            setState(() {
              _schemes = items;
              _isLoading = false;
            });
          }
        },
      );
      if (mounted && request == _request) {
        setState(() {
          _schemes = list;
          _isLoading = false;
        });
      }
    } catch (e) {
      if (mounted && request == _request) {
        setState(() {
          _errorMessage = e.toString();
          _isLoading = false;
        });
      }
    }
  }

  Widget _schemeHelp(bool ml) {
    final message = ml
        ? 'ഇവിടെ പദ്ധതികൾ ഉറപ്പാക്കാൻ കഴിഞ്ഞില്ല. സർക്കാർ പദ്ധതികൾ അറിയാൻ താഴെയുള്ള കെട്ടിട ചിഹ്നം അമർത്തൂ. സഹായത്തിന് കൃഷിഭവനിൽ ചോദിക്കാം.'
        : 'I could not confirm any schemes here. Tap the building to search the government portal, or ask your local agriculture office for help.';
    return ListView(padding: const EdgeInsets.all(20), children: [
      Text(message),
      const SizedBox(height: 16),
      FilledButton.icon(
          icon: const Icon(Icons.volume_up),
          label: Text(ml ? 'കേൾക്കാം' : 'Listen'),
          onPressed: () =>
              TTSService.speak(message, language: ml ? 'ml' : 'en')),
      OutlinedButton.icon(
          icon: const Icon(Icons.account_balance),
          label: Text(ml ? 'സർക്കാർ പദ്ധതികൾ നോക്കാം' : 'Search myScheme'),
          onPressed: () async {
            try {
              if (await launchUrl(Uri.https('www.myscheme.gov.in', '/'),
                  mode: LaunchMode.externalApplication)) {
                return;
              }
            } catch (_) {/* Offer the address when no browser is installed. */}
            if (mounted) {
              ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
                  content: SelectableText('https://www.myscheme.gov.in/')));
            }
          }),
      if (_errorMessage != null)
        TextButton.icon(
            icon: const Icon(Icons.refresh),
            label: Text(ml ? 'വീണ്ടും നോക്കാം' : 'Try again'),
            onPressed: _loadSchemes),
    ]);
  }

  void _showSchemeDetails(GovernmentScheme scheme) {
    final l10n = context.l10n;
    final langCode = l10n.locale.languageCode;
    final displayName = scheme.localizedName(langCode);
    final displayDescription = scheme.localizedDescription(langCode);
    final isTranslated = scheme.isTranslated(langCode);

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (context) {
        return DraggableScrollableSheet(
          expand: false,
          initialChildSize: 0.75,
          maxChildSize: 0.95,
          minChildSize: 0.5,
          builder: (context, scrollController) {
            return Padding(
              padding: const EdgeInsets.all(24),
              child: ListView(
                controller: scrollController,
                children: [
                  Center(
                    child: Container(
                      width: 40,
                      height: 4,
                      decoration: BoxDecoration(
                        color: Colors.grey.shade300,
                        borderRadius: BorderRadius.circular(2),
                      ),
                    ),
                  ),
                  const SizedBox(height: 16),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Flexible(
                        child: Container(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 10, vertical: 4),
                          decoration: BoxDecoration(
                            color: Colors.blue.shade50,
                            borderRadius: BorderRadius.circular(8),
                          ),
                          child: Text(
                            scheme.code,
                            style: TextStyle(
                              color: Colors.blue.shade900,
                              fontWeight: FontWeight.bold,
                            ),
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Text(
                        scheme.level == 'CENTRAL'
                            ? l10n.schemesCentral
                            : l10n.schemesState,
                        style: TextStyle(
                          color: Colors.green.shade800,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Text(
                    displayName,
                    style: const TextStyle(
                        fontSize: 20, fontWeight: FontWeight.bold),
                  ),
                  if (l10n.isMalayalam && !isTranslated) ...[
                    const SizedBox(height: 10),
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: const Color(0xFFFFF8E1),
                        borderRadius: BorderRadius.circular(8),
                        border: Border.all(color: const Color(0xFFFFE082)),
                      ),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Icon(Icons.info_outline,
                              size: 18, color: Color(0xFFF57F17)),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              l10n.schemesTranslationUnavailableNote,
                              style: const TextStyle(
                                  fontSize: 12, color: Color(0xFF5D4037)),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                  const SizedBox(height: 12),
                  Text(
                    displayDescription,
                    style: TextStyle(
                        fontSize: 14, color: Colors.grey.shade800, height: 1.4),
                  ),
                  const Divider(height: 32),
                  if (scheme.benefits.isNotEmpty) ...[
                    Text(
                      l10n.schemesBenefits,
                      style: const TextStyle(
                          fontSize: 16, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 8),
                    ...scheme.benefits.map((b) => Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Icon(Icons.check_circle,
                                  size: 16, color: Colors.green),
                              const SizedBox(width: 8),
                              Expanded(
                                  child: Text(b,
                                      style: const TextStyle(fontSize: 13))),
                            ],
                          ),
                        )),
                    const SizedBox(height: 16),
                  ],
                  Container(
                    margin: const EdgeInsets.only(bottom: 16),
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: const Color(0xFFFFF8E1),
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(color: const Color(0xFFFFE082)),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Icon(Icons.info_outline,
                            size: 18, color: Color(0xFFF57F17)),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            l10n.isMalayalam
                                ? 'സർക്കാർ മാർഗ്ഗനിർദ്ദേശങ്ങളെ അടിസ്ഥാനമാക്കിയുള്ളതാണ് ഈ അർഹതാ മാനദണ്ഡങ്ങൾ. അന്തിമ പരിശോധന ഔദ്യോഗിക വകുപ്പുമായി സ്ഥിരീകരിക്കേണ്ടതാണ്.'
                                : 'Eligibility shown is indicative based on government guidelines. Final approval and verification must be confirmed with the official implementing department.',
                            style: const TextStyle(
                                fontSize: 12, color: Color(0xFF5D4037)),
                          ),
                        ),
                      ],
                    ),
                  ),
                  if (scheme.eligibility.isNotEmpty) ...[
                    Text(
                      l10n.schemesEligibility,
                      style: const TextStyle(
                          fontSize: 16, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 8),
                    ...scheme.eligibility.map((e) => Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Icon(Icons.verified_user_outlined,
                                  size: 16, color: Colors.blue),
                              const SizedBox(width: 8),
                              Expanded(
                                  child: Text(e,
                                      style: const TextStyle(fontSize: 13))),
                            ],
                          ),
                        )),
                    const SizedBox(height: 16),
                  ],
                  if (scheme.documents.isNotEmpty) ...[
                    Text(
                      l10n.schemesDocuments,
                      style: const TextStyle(
                          fontSize: 16, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 8),
                    ...scheme.documents.map((d) => Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Icon(Icons.description_outlined,
                                  size: 16, color: Colors.orange),
                              const SizedBox(width: 8),
                              Expanded(
                                  child: Text(d,
                                      style: const TextStyle(fontSize: 13))),
                            ],
                          ),
                        )),
                  ],
                  const SizedBox(height: 24),
                  if (scheme.officialUrl != null &&
                      scheme.officialUrl!.isNotEmpty) ...[
                    Container(
                      margin: const EdgeInsets.only(bottom: 12),
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: const Color(0xFFE8F5E9),
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Row(
                        children: [
                          const Icon(Icons.link, color: Colors.green, size: 18),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Builder(
                              builder: (context) {
                                final portalLink =
                                    '${l10n.actionOpenOfficialPortal}: ${scheme.officialUrl}';
                                return Text(
                                  portalLink,
                                  style: const TextStyle(
                                      fontSize: 12,
                                      color: Color(0xFF1B5E20),
                                      fontWeight: FontWeight.bold),
                                );
                              },
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                  ElevatedButton(
                    onPressed: () => Navigator.pop(context),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: Colors.green,
                      padding: const EdgeInsets.symmetric(vertical: 14),
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12)),
                    ),
                    child: Text(
                      l10n.actionClose,
                      style: const TextStyle(color: Colors.white, fontSize: 16),
                    ),
                  ),
                ],
              ),
            );
          },
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final l10n = context.l10n;

    return Scaffold(
      backgroundColor: const Color(0xFFF5FAF5),
      appBar: AppBar(
        backgroundColor: const Color(0xFF163F26),
        foregroundColor: Colors.white,
        title: Text(
          l10n.schemesTitle,
          style:
              const TextStyle(color: Colors.white, fontWeight: FontWeight.bold),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh, color: Colors.white),
            onPressed: _loadSchemes,
            tooltip: l10n.actionRefresh,
          ),
        ],
      ),
      body: Column(
        children: [
          // Filter Chips (hide when no schemes exist so empty state is clean)
          if (_isLoading || _schemes.isNotEmpty)
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
              child: Row(
                children: [
                  _buildFilterChip(
                      l10n.isMalayalam ? 'എല്ലാം' : 'All Sectors', null),
                  _buildFilterChip(l10n.isMalayalam ? 'വിളകൾ' : 'Crops', 'CROP'),
                  _buildFilterChip(
                      l10n.isMalayalam
                          ? 'ക്ഷീരം & കന്നുകാലി'
                          : 'Dairy & Livestock',
                      'LIVESTOCK'),
                  _buildFilterChip(
                      l10n.isMalayalam ? 'കോഴിവളർത്തൽ' : 'Poultry', 'POULTRY'),
                  _buildFilterChip(
                      l10n.isMalayalam ? 'മത്സ്യബന്ധനം' : 'Fisheries',
                      'AQUACULTURE'),
                ],
              ),
            ),
          Expanded(
            child: _isLoading
                ? LoadingWidget(
                    message: l10n.isMalayalam
                        ? 'പദ്ധതികൾ ശേഖരിക്കുന്നു...'
                        : 'Fetching state and central schemes...')
                : _schemes.isEmpty
                    ? _schemeHelp(l10n.isMalayalam)
                    : RefreshIndicator(
                        onRefresh: _loadSchemes,
                        child: ListView.builder(
                          physics: const AlwaysScrollableScrollPhysics(),
                          padding: const EdgeInsets.only(bottom: 24),
                          itemCount: _schemes.length,
                          itemBuilder: (context, index) {
                            final scheme = _schemes[index];
                            return SchemeCard(
                              scheme: scheme,
                              onTap: () => _showSchemeDetails(scheme),
                            );
                          },
                        ),
                      ),
          ),
        ],
      ),
    );
  }

  Widget _buildFilterChip(String label, String? sector) {
    final isSelected = _selectedSector == sector;
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: FilterChip(
        label: Text(label),
        selected: isSelected,
        selectedColor: Colors.green.shade100,
        checkmarkColor: Colors.green.shade900,
        labelStyle: TextStyle(
          color: isSelected ? Colors.green.shade900 : Colors.black87,
          fontWeight: isSelected ? FontWeight.bold : FontWeight.normal,
        ),
        onSelected: (_) {
          setState(() {
            _selectedSector = sector;
          });
          _loadSchemes();
        },
      ),
    );
  }
}
