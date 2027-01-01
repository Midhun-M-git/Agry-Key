import 'package:connectivity_plus/connectivity_plus.dart';
import '../utils/farm_questions.dart';
import '../utils/market_conversation.dart';
import '../utils/farm_tool.dart';
import 'all_services_screen.dart';
import 'package:geolocator/geolocator.dart';
import '../widgets/farm_voice.dart';
import '../services/planting_cycle.dart';
import '../utils/soil_voice.dart';
import '../services/mic_turn.dart';
import '../services/cloud_speech.dart';
import '../utils/crop_guide.dart';
import '../utils/plot_budget.dart';
import '../utils/reply_style.dart';
import '../utils/plot_dialogue.dart';
import '../services/voice_navigation_service.dart';
import '../utils/farm_intent.dart';
import '../utils/crop_brief.dart';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import '../utils/localization.dart';
import '../core/app_state.dart';
import '../core/api_config.dart';
import '../services/tts_service.dart';
import '../utils/buyer_comparison.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;

import 'package:flutter_riverpod/flutter_riverpod.dart';

bool usableChatReply(Object? value, String question) {
  if (value is! String) return false;
  String normalize(String s) =>
      s.trim().toLowerCase().replaceFirst(RegExp(r'[.!? ]+$'), '');
  final text = normalize(value);
  return text != normalize(question) &&
      RegExp(r'[\p{L}\p{N}]', unicode: true).hasMatch(text) &&
      !RegExp(r'^(?:<|\[|\{|```|advisory unavailable:)').hasMatch(text) &&
      !const {
        'null',
        'none',
        'undefined',
        'n/a',
        'nan',
        'error',
        'ok',
        'no response',
        'no answer',
        'unknown',
        'sorry',
        "i don't know",
        'അറിയില്ല',
        'വിവരമില്ല'
      }.contains(text);
}

class AIAssistantScreen extends ConsumerStatefulWidget {
  final PlotDialogue? plotDialogue;
  final LocationState? voiceLocation;
  final bool startReview;
  final bool startOffline;
  final bool startMarketReport;
  final bool voiceFirst;
  final VoidCallback? onHarvest;
  final Future<void> Function(FarmTool)? onTool;
  final CropGuide? Function()? fieldGuide;
  final Future<String?> Function()? checkSoil;
  final String? Function()? screenSummary;
  final String Function()? fieldStatus;
  final http.Client? client;
  final String? plantedCrop;
  final String? initialQuestion;
  final String? initialAnswer;
  final CropBrief? brief;
  final CropGuide? guide;
  const AIAssistantScreen(
      {super.key,
      this.client,
      this.voiceFirst = false,
      this.plotDialogue,
      this.voiceLocation,
      this.startReview = false,
      this.startOffline = false,
      this.startMarketReport = false,
      this.onTool,
      this.onHarvest,
      this.checkSoil,
      this.fieldGuide,
      this.screenSummary,
      this.fieldStatus,
      this.brief,
      this.guide,
      this.plantedCrop,
      this.initialQuestion,
      this.initialAnswer});

  @override
  ConsumerState<AIAssistantScreen> createState() => _AIAssistantScreenState();
}

class _AIAssistantScreenState extends ConsumerState<AIAssistantScreen>
    with WidgetsBindingObserver {
  final TextEditingController questionController = TextEditingController();
  final ScrollController _scrollController = ScrollController();
  late stt.SpeechToText speech;
  CropBrief? get _brief => widget.guide?.current.brief ?? widget.brief;
  bool _voiceView = false;
  String? _notice;
  bool _micUnavailable = false;
  bool _cloudBusy = false;
  late final _offers = BuyerComparison(_budget.ml);
  late final _budget =
      PlotBudget(AppState.language == 'Malayalam' || AppState.language == 'ml');
  final _markets = MarketConversation();
  bool get _comparing => _offers.active;
  bool get _enteringAmount =>
      _comparing ||
      _budget.active ||
      widget.plotDialogue?.extraPrompt != null ||
      widget.plotDialogue?.awaitingOffer == true;
  CropGuide? _field;
  bool isListening = false;
  MicTurn? _turn;
  int _silences = 0;
  bool _isLoading = false;

  final List<Map<String, dynamic>> _messages = [];

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _client = widget.client ?? http.Client();
    _offline = widget.startOffline;
    speech = stt.SpeechToText();
    _lastEstimate = _brief != null;
    final guide = widget.guide;
    if (guide != null) {
      final opening = '${guide.summary} ${guide.help}';
      final answer =
          guide.answer(widget.initialQuestion ?? '', opening) ?? opening;
      if (_brief != null) _conversation = FarmConversation(_brief!);
      _messages.add({'isUser': false, 'text': answer});
      _speak = _handsFree = !TTSService.isMuted;
      if (_handsFree) {
        WidgetsBinding.instance.addPostFrameCallback((_) async {
          if (mounted && _handsFree && _generation == 0) {
            await _readAndListen(answer, 0);
          }
        });
      }
      return;
    }
    final brief = _brief;
    if (brief != null) {
      _conversation = FarmConversation(brief);
      _messages.add({'isUser': false, 'text': brief.intro});
      _speak = _handsFree = !TTSService.isMuted;
      if (_handsFree) {
        WidgetsBinding.instance.addPostFrameCallback((_) async {
          if (!mounted || !_handsFree || _generation != 0) return;
          await _readAndListen(brief.intro, 0);
        });
      }
      return;
    }
    _welcome();
    if (widget.voiceFirst) {
      _voiceView = true;
      _handsFree = true;
      _speak = !TTSService.isMuted;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted || !_handsFree || _generation != 0) return;
        if (widget.startMarketReport) {
          _sendQuestion(_budget.ml ? 'വിപണി വിവരം' : 'market report');
          return;
        }
        final intro = widget.startReview &&
                (_speak || widget.plotDialogue?.openingExtra != null)
            ? widget.plotDialogue?.opening()
            : null;
        if (intro == null) {
          startListening();
        } else {
          setState(() => _messages
              .add({'isUser': false, 'text': intro, 'localOnly': true}));
          if (_speak) {
            _readAndListen(intro, 0);
          } else {
            startListening();
          }
        }
      });
    }
    if (widget.initialQuestion != null && widget.initialAnswer != null) {
      _messages.add({'isUser': true, 'text': widget.initialQuestion});
      _messages.add({'isUser': false, 'text': widget.initialAnswer});
      _speak = true;
      _scrollToBottom();
    } else if (widget.initialQuestion != null) {
      questionController.text = widget.initialQuestion!;
    }
  }

  bool _speak = false;
  bool _handsFree = false;
  bool _interruptible = false;
  // Once offline, stay local for this conversation until explicitly changed.
  bool _offline = false;
  final _networkAge = Stopwatch();
  Future<void> _checkConnection() async {
    if (_offline ||
        (_networkAge.isRunning &&
            _networkAge.elapsed < const Duration(seconds: 15))) {
      return;
    }
    _networkAge
      ..reset()
      ..start();
    final generation = _generation;
    try {
      final networks = await Connectivity()
          .checkConnectivity()
          .timeout(const Duration(milliseconds: 500));
      if (mounted &&
          generation == _generation &&
          networks.length == 1 &&
          networks.first == ConnectivityResult.none) {
        setState(() => _offline = true);
      }
    } catch (_) {
      // Connectivity is a hint. Manual selection also works without the plugin.
    }
  }

  void _changeMode() {
    if (_isLoading || _cloudBusy) return;
    _endVoice(keepQuestion: true);
    questionController.clear();
    setState(() {
      _offline = !_offline;
      _notice = _offline
          ? L10n.get(
              'Using saved farm information. Tap the mic or a picture. Speech needs a phone language pack.',
              'ഫോണിലുള്ള കൃഷിവിവരങ്ങൾ ഉപയോഗിക്കും. മൈക്കോ ചിത്രമോ തൊടൂ. സംസാരിക്കാൻ ഫോണിൽ ഭാഷാ പാക്ക് വേണം.')
          : null;
    });
    if (_offline && !TTSService.isMuted) TTSService.speak(_notice!);
  }

  String _playing = '';
  ReplyStyle _style = ReplyStyle.auto;
  bool _lastEstimate = false;
  bool _talking = false;
  FarmConversation? _conversation;
  int _micSession = 0;

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.hidden) {
      _endVoice();
    }
  }

  void _endVoice({bool keepQuestion = false}) {
    _generation++;
    _isLoading = false;
    _playing = '';
    if (!keepQuestion) {
      _markets.clear();
      widget.plotDialogue?.clear();
      _budget.clear();
      _offers.clear();
    }
    _micSession++;
    _turn?.close();
    _talking = false;
    if (isListening) stopListening();
    if (_speak) TTSService.stop();
    setState(() {
      _handsFree = false;
      _speak = false;
    });
  }

  int _generation = 0;

  late final http.Client _client;

  void _welcome() {
    _messages.add({
      'isUser': false,
      'text': L10n.get(
          'Hi! What’s happening on your farm today? You can talk or type, and we’ll take it one step at a time.',
          'നമസ്കാരം! ഇന്ന് കൃഷിയിടത്തിൽ എന്തൊക്കെയുണ്ട്? സംസാരിക്കാം, അല്ലെങ്കിൽ എഴുതാം. നമുക്ക് ഒരുമിച്ച് നോക്കാം.')
    });
  }

  @override
  void dispose() {
    _turn?.close();
    _generation++;
    WidgetsBinding.instance.removeObserver(this);
    if (widget.client == null) _client.close();
    if (isListening) speech.cancel();
    if (_speak) TTSService.stop();
    questionController.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  void _missedSpeech() {
    if (!mounted ||
        _talking ||
        !isListening ||
        ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    setState(() {
      if (_voiceView) {
        _notice = L10n.get('I missed that. Tap the mic and say it again.',
            'കേൾക്കാൻ കഴിഞ്ഞില്ല. മൈക്ക് തൊട്ട് ഒന്നുകൂടി പറയാമോ?');
        questionController.clear();
      }
      isListening = false;
      _handsFree = false;
    });
    if (_voiceView && _enteringAmount) {
      setState(() => _notice = null);
      if (_speak) {
        TTSService.speak(L10n.get('Tap the number pad or say the amount again.',
            'സംഖ്യ നൽകാം എന്ന ബട്ടൺ തൊടൂ. അല്ലെങ്കിൽ മൈക്ക് തൊട്ട് തുക വീണ്ടും പറയൂ.'));
      }
      return;
    }
    if (_speak && !_talking) {
      if (widget.plotDialogue?.awaitingAnswer == true) {
        setState(() => _notice = null);
        TTSService.speak(L10n.get(
            'You can tap the green tick for yes or the cross for no.',
            'വേണമെങ്കിൽ പച്ച ടിക്ക് തൊടൂ. വേണ്ടെങ്കിൽ കുരിശ് തൊടൂ.'));
        return;
      }
      if (_voiceView && widget.plotDialogue != null) {
        final hint = L10n.get(
            'Tap a picture for your field, profit, rain or prices. Hold it to hear the question.',
            'കൃഷി, ലാഭം, മഴ, വില എന്നിവയ്ക്ക് ചിത്രം തൊടൂ. ചോദ്യം കേൾക്കാൻ അമർത്തിപ്പിടിക്കൂ.');
        setState(() => _notice = hint);
        TTSService.speak(hint);
        return;
      }
      TTSService.speak(L10n.get(
          _voiceView
              ? 'I missed that. Tap the mic to try again or open the grid and hold a picture to hear its name.'
              : 'I missed that. Tap the microphone to try again.',
          _voiceView
              ? 'കേട്ടില്ല. വീണ്ടും പറയാൻ മൈക്ക് തൊടൂ. അല്ലെങ്കിൽ സേവനങ്ങൾ തുറന്ന് ചിത്രത്തിൽ അമർത്തിപ്പിടിച്ചാൽ പേര് കേൾക്കാം.'
              : 'വ്യക്തമായി കേട്ടില്ല. വീണ്ടും പറയാൻ മൈക്ക് അമർത്തൂ.'));
    }
    if (_voiceView) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(L10n.get(
            'I missed that. Tap the mic to repeat, or choose a question.',
            'വ്യക്തമായി കേട്ടില്ല. മൈക്ക് അമർത്തി വീണ്ടും പറയൂ, അല്ലെങ്കിൽ ഒരു ചോദ്യം തിരഞ്ഞെടുക്കൂ.'))));
  }

  Future<void> startListening({bool duringReply = false}) async {
    if (_isLoading || isListening) return;
    if (questionController.text.trim().isNotEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('Send or clear your draft before speaking.')));
      return;
    }
    final session = ++_micSession;
    if (!duringReply) await TTSService.stop();
    if (!mounted || session != _micSession) return;
    try {
      if (!_networkAge.isRunning ||
          _networkAge.elapsed >= const Duration(seconds: 15)) {
        await _checkConnection();
        if (!mounted || session != _micSession) return;
      }
      final available = await speech.initialize();
      if (!mounted ||
          session != _micSession ||
          ModalRoute.of(context)?.isCurrent != true) {
        return;
      }
      if (!available) throw StateError('speech unavailable');
      setState(() {
        isListening = true;
        _notice = null;
        _micUnavailable = false;
        _speak = !TTSService.isMuted;
      });
      final generation = duringReply ? _generation : ++_generation;
      final turn = _turn = MicTurn();
      var partial = '';
      void submit(String words) {
        turn.close();
        _silences = 0;
        setState(() => isListening = false);
        if (stopVoice(words)) {
          questionController.clear();
          _endVoice();
          return;
        }
        _sendQuestion(words);
      }

      // Recover a question only from this listening session. Never execute
      // a tool request from an unfinished recognition result.
      bool recoverQuestion() {
        if (_enteringAmount ||
            _markets.discussingQuote ||
            PlotDialogue.mayContainPrice(partial) ||
            !_voiceView ||
            _talking ||
            !isListening ||
            ModalRoute.of(context)?.isCurrent != true ||
            (partial.split(RegExp(r'\s+')).length < 3 &&
                widget.plotDialogue?.shortFollowUp(partial) != true) ||
            FarmTool.requested(CropGuide.clean(partial)) != null) {
          return false;
        }
        submit(partial);
        return true;
      }

      turn.bind(speech, (error) async {
        if (!mounted || session != _micSession || generation != _generation) {
          return;
        }
        final quiet = error == null ||
            error.contains('no_match') ||
            error.contains('speech_timeout');
        if (quiet && recoverQuestion()) return;
        if (!_offline &&
            error != null &&
            error.contains('network') &&
            !_talking &&
            partial.isEmpty) {
          setState(() {
            _offline = true;
            isListening = false;
          });
          await startListening();
          return;
        }
        if (!quiet && !_talking) {
          final message = _offline && !error.contains('permission')
              ? L10n.get(
                  'Offline speech unavailable. Tap a picture or install a speech pack.',
                  'ഓഫ്‌ലൈനിൽ കേൾക്കാനായില്ല. ചിത്രം തൊടൂ അല്ലെങ്കിൽ ഫോണിൽ ഭാഷാ പാക്ക് ചേർക്കൂ.')
              : error.contains('language')
                  ? L10n.get(
                      'Check that your phone supports speech recognition in the selected language.',
                      'തിരഞ്ഞെടുത്ത ഭാഷയിൽ ശബ്ദം തിരിച്ചറിയാൻ ഫോണിന് കഴിയുമോ എന്ന് പരിശോധിക്കൂ.')
                  : error.contains('network')
                      ? L10n.get(
                          'Check your internet connection and tap the mic again.',
                          'ഇന്റർനെറ്റ് കണക്ഷൻ പരിശോധിച്ച് വീണ്ടും മൈക്ക് തൊടൂ.')
                      : L10n.get(
                          'Check microphone access and speech recognition on your phone.',
                          'ഫോണിൽ മൈക്കിനും ശബ്ദം തിരിച്ചറിയാനും അനുമതിയുണ്ടോ എന്ന് നോക്കൂ.');
          setState(() {
            isListening = false;
            _handsFree = false;
            _micUnavailable = error.contains('permission');
            _notice = message;
            if (_voiceView) questionController.clear();
          });
          if (_speak) TTSService.speak(message);
          if (!_voiceView) {
            ScaffoldMessenger.of(context)
                .showSnackBar(SnackBar(content: Text(message)));
          }
          return;
        }
        if (quiet &&
            !_talking &&
            _handsFree &&
            questionController.text.isEmpty &&
            _silences++ < 2) {
          setState(() => isListening = false);
          if (_silences == 1 && widget.guide != null && !_talking && _speak) {
            await TTSService.speak(widget.guide!.t(
                'I am listening. Say repeat or help.',
                'ഞാൻ കേൾക്കുന്നുണ്ട്. വീണ്ടും, അല്ലെങ്കിൽ സഹായം എന്ന് പറയൂ.'));
          } else {
            await Future<void>.delayed(const Duration(milliseconds: 450));
          }
          if (mounted &&
              session == _micSession &&
              generation == _generation &&
              _handsFree &&
              ModalRoute.of(context)?.isCurrent == true &&
              questionController.text.isEmpty) {
            await startListening();
          }
          return;
        }
        _missedSpeech();
        setState(() => isListening = false);
      });

      await speech.listen(
          onSoundLevelChange: turn.sound,
          listenOptions: MicTurn.options(MicTurn.localeFor(AppState.language),
              offline: _offline),
          onResult: (result) {
            if (!mounted ||
                !turn.active ||
                session != _micSession ||
                generation != _generation) {
              return;
            }
            if (duringReply &&
                _talking &&
                replyEcho(_playing, result.recognizedWords)) {
              if (result.finalResult) {
                turn.close();
                setState(() => isListening = false);
              }
              return;
            }
            if (_talking && result.recognizedWords.trim().isNotEmpty) {
              _talking = false;
              TTSService.stop();
            }
            final words = result.recognizedWords.trim();
            if (words.isNotEmpty) {
              partial = words;
              questionController.text = words;
            }
            if (!result.finalResult) return;
            if (words.isNotEmpty) {
              final safeToRecover = widget.plotDialogue != null &&
                  !_markets.discussingQuote &&
                  !_enteringAmount &&
                  !_comparing &&
                  !_budget.active &&
                  !duringReply &&
                  !stopVoice(words) &&
                  FarmTool.requested(CropGuide.clean(words)) == null;
              submit(safeToRecover
                  ? FarmQuestions.recover(words,
                      result.alternates.skip(1).map((r) => r.recognizedWords))
                  : words);
            } else if (!recoverQuestion()) {
              turn.close();
              _missedSpeech();
            }
          });
    } catch (_) {
      if (!mounted || session != _micSession) return;
      _turn?.close();
      setState(() {
        isListening = false;
        _handsFree = false;
      });
      if (_speak && !duringReply && ModalRoute.of(context)?.isCurrent == true) {
        TTSService.speak(L10n.get(
            'The microphone is unavailable. Check microphone access in settings.',
            'മൈക്ക് ലഭ്യമല്ല. ഫോണിലെ ക്രമീകരണങ്ങളിൽ മൈക്കിന് അനുമതി ഉണ്ടോ എന്ന് നോക്കൂ.'));
      }
      if (_voiceView) {
        _micUnavailable = true;
        setState(() => _notice = L10n.get(
            'I can’t hear you yet. Check microphone access and speech recognition on this phone, then tap the mic.',
            'ശബ്ദം കേൾക്കുന്നില്ല. ഫോണിൽ മൈക്കിനും ശബ്ദം തിരിച്ചറിയാനും അനുമതിയുണ്ടോ എന്ന് നോക്കൂ. വീണ്ടും മൈക്ക് തൊടൂ.'));
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(L10n.get(
              'Microphone unavailable. Tap a question or type.',
              'മൈക്ക് ലഭ്യമല്ല. ചോദ്യം തിരഞ്ഞെടുക്കുക അല്ലെങ്കിൽ എഴുതുക.'))));
    }
  }

  Future<void> stopListening() async {
    _turn?.close();
    _micSession++;
    _generation++;
    await speech.cancel();
    if (mounted) setState(() => isListening = false);
  }

  Future<void> _repeatOnline() async {
    if (_offline ||
        _cloudBusy ||
        isListening ||
        _isLoading ||
        _enteringAmount) {
      return;
    }
    final session = ++_micSession;
    setState(() => _cloudBusy = true);
    await TTSService.stop();
    if (!mounted) return;
    final words = session == _micSession
        ? await CloudSpeech.retry(
            context,
            TTSService.getLocaleForLanguage(AppState.language)
                .replaceAll('-', '_'))
        : null;
    if (!mounted) return;
    setState(() => _cloudBusy = false);
    if (session != _micSession || ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    if (words == null || words.isEmpty) {
      setState(() => _notice = L10n.get(
          'No online transcript. Tap the microphone or choose a service.',
          'ഓൺലൈനിൽ വാക്കുകൾ കിട്ടിയില്ല. മൈക്ക് തൊടൂ അല്ലെങ്കിൽ സേവനം തിരഞ്ഞെടുക്കൂ.'));
      return;
    }
    setState(() {
      _notice = null;
      _handsFree = true;
      _speak = !TTSService.isMuted;
    });
    await _sendQuestion(words);
  }

  Future<void> _sendQuestion(String text) async {
    final question = text.trim();
    if (question.isEmpty || _isLoading || isListening) return;
    final q = CropGuide.clean(question);
    questionController.clear();
    final marketLocation = widget.voiceLocation ?? AppState.advisoryLocation;
    final marketTurn = !_enteringAmount
        ? _markets.prepare(
            question, marketLocation.state, marketLocation.district, _budget.ml)
        : null;
    if (marketTurn != null) widget.plotDialogue?.clear();
    final localTurn = marketTurn == null &&
            !_comparing &&
            !_budget.active &&
            (_voiceView || widget.voiceFirst)
        ? widget.plotDialogue?.answer(question)
        : null;
    final startComparison =
        widget.plotDialogue?.takeComparisonRequest() == true;
    final tool = marketTurn == null &&
            !startComparison &&
            localTurn == null &&
            !PlotBudget.requested(question)
        ? FarmTool.requested(q)
        : null;
    if (tool != null && !SoilVoice.requested(q) && !CropGuide.opens(q)) {
      if (tool == FarmTool.harvest && widget.onHarvest == null) {
        _notice = L10n.get('Choose your field before recording the harvest.',
            'വിളവ് ചേർക്കാൻ ആദ്യം കൃഷിയിടം തിരഞ്ഞെടുക്കൂ.');
        setState(() {});
        await _readAndListen(_notice!, _generation);
        return;
      }
      _pauseVoice(keepQuestion: tool == FarmTool.chat);
      if (tool == FarmTool.chat) {
        setState(() => _voiceView = false);
        _scrollToBottom();
        return;
      }
      if (tool == FarmTool.harvest) {
        widget.onHarvest!();
      } else if (widget.onTool != null) {
        await widget.onTool!(tool);
      } else {
        await Navigator.push(
            context,
            MaterialPageRoute(
                builder: (_) => farmDestination(tool,
                    planted: widget.plantedCrop, harvest: widget.onHarvest)));
      }
      return;
    }
    if (_voiceView &&
        const {'help', 'what can you do', 'സഹായം', 'എന്തൊക്കെ ചെയ്യാം'}
            .contains(q)) {
      final hint = L10n.get(
          'Ask about your field, say “market report” or “tomato price”, or ask to open the farm map.',
          'കൃഷിയെക്കുറിച്ച് ചോദിക്കാം. വിപണി വിവരം, തക്കാളി വില, അല്ലെങ്കിൽ മാപ്പ് തുറക്കൂ എന്ന് പറയാം.');
      setState(() => _messages.add({'isUser': false, 'text': hint}));
      await _readAndListen(hint, _generation);
      return;
    }
    if (widget.fieldGuide != null) {
      final crop = declaredPlanting(question);
      if (crop != null && Navigator.canPop(context)) {
        _endVoice();
        Navigator.pop(context, crop);
        return;
      }
    }
    final wantsGuide = CropGuide.opens(q) ||
        const {
          'what should i plant next',
          'which crop should i grow',
          'എന്ത് നടാം',
          'ഏത് വിള നടണം',
          'എന്ത് കൃഷി ചെയ്യാം'
        }.contains(q);
    if (wantsGuide && widget.guide == null) {
      _field ??= widget.fieldGuide?.call();
    }
    final guide = widget.guide ?? _field;
    if (_voiceView && guide != null && _field != null && wantsGuide) {
      _conversation = guide.current.brief == null
          ? null
          : FarmConversation(guide.current.brief!);
    }
    if (guide != null || _voiceView || widget.voiceFirst) {
      final command = VoiceNavigationService.parseCommand(q);
      if (command == VoiceCommand.goBack ||
          const {'go back', 'back', 'തിരിച്ചു പോകൂ', 'തിരികെ', 'പിന്നോട്ട്'}
              .contains(q)) {
        _endVoice();
        Navigator.maybePop(context);
        return;
      }
      if (command == VoiceCommand.stopSpeaking ||
          const {'stop', 'നിർത്തൂ'}.contains(q)) {
        _endVoice();
        return;
      }
      if (marketTurn == null &&
          localTurn == null &&
          command != null &&
          const {
            VoiceCommand.openMarket,
            VoiceCommand.openWeather,
            VoiceCommand.openFarmMap,
            VoiceCommand.openProfitPlanner,
            VoiceCommand.openProfile,
            VoiceCommand.openSchemes,
            VoiceCommand.openCommunity,
            VoiceCommand.openCropPlanner,
            VoiceCommand.openProducts,
            VoiceCommand.openOrders,
            VoiceCommand.openAlerts
          }.contains(command) &&
          !CropGuide.opens(q) &&
          RegExp(r'^(open |show |go to |തുറക്കൂ )| തുറക്കൂ$').hasMatch(q)) {
        _endVoice();
        await VoiceNavigationService.executeCommand(
            context: context, command: command, ref: ref);
        return;
      }
    }
    final generation = ++_generation;
    if (_talking) {
      _talking = false;
      await TTSService.stop();
      if (!mounted || generation != _generation) return;
    }
    final history = _messages
        .skip(_brief == null && guide == null ? 1 : 0)
        .where((m) => m['failed'] != true)
        .toList();
    final shareable = history.where((m) => m['localOnly'] != true).toList();
    final recent = shareable.length > 10
        ? shareable.sublist(shareable.length - 10)
        : shareable;
    questionController.clear();
    setState(() {
      _messages.add({'isUser': true, 'text': question});
      _isLoading = true;
    });
    _scrollToBottom();
    String answer;
    if (!_voiceView) await _checkConnection();
    if (!mounted || generation != _generation) return;
    var localOnly = _offline;
    if (_offline) _messages.last['localOnly'] = true;
    bool failed = false;
    try {
      final previous = guide?.index;
      final last = history
          .where((m) => m['isUser'] == false)
          .lastOrNull?['text'] as String?;
      String? guided;
      final command = VoiceNavigationService.parseCommand(q);
      final farmReview =
          RegExp(r'my farm|ente krishi|എന്റെ കൃഷി').hasMatch(q) &&
              RegExp(r'how is|how.s|doing|എങ്ങനെ|എങ്ങന|engh?ane|enghne|pokunnu')
                  .hasMatch(q);
      if (PlotBudget.requested(question)) {
        _offers.clear();
      }
      final comparison = marketTurn != null || localTurn != null
          ? null
          : _budget.reply(question) ??
              _offers.reply(startComparison ? 'compare offers' : question);
      if (marketTurn != null) {
        localOnly = true;
        _messages.last['localOnly'] = true;
        guided = await marketTurn(_offline);
        if (!mounted || generation != _generation) return;
      } else if (localTurn != null) {
        localOnly = true;
        _messages.last['localOnly'] = true;
        guided =
            await widget.plotDialogue!.resolve(localTurn, offline: _offline);
        if (!mounted || generation != _generation) return;
      } else if (comparison != null) {
        localOnly = true;
        _messages.last['localOnly'] = true;
        guided = comparison;
      } else if (farmReview &&
          widget.fieldStatus != null &&
          RegExp(r'profit|labham|laabham|ലാഭ').hasMatch(q)) {
        localOnly = true;
        _messages.last['localOnly'] = true;
        guided = [
          widget.fieldStatus!(),
          L10n.get('For two buyers, say “compare offers”.',
              'രണ്ട് വാങ്ങുന്നവരുണ്ടെങ്കിൽ “വില താരതമ്യം ചെയ്യാം” എന്ന് പറയൂ.'),
        ].join(' ');
      } else if (!_offline &&
          widget.checkSoil != null &&
          SoilVoice.requested(q)) {
        guided = await widget.checkSoil!();
        if (!mounted || generation != _generation) return;
      } else if (command == VoiceCommand.readScreen &&
          widget.screenSummary != null) {
        guided = widget.screenSummary!();
        if (guided?.trim().isEmpty == true) guided = null;
      } else if (const {
        'repeat',
        'say that again',
        'വീണ്ടും',
        'ഒന്നുകൂടി',
        'വീണ്ടും പറയൂ'
      }.contains(q)) {
        guided = last;
      } else if (guide != null) {
        guided = guide.answer(
            wantsGuide && !CropGuide.opens(q) ? 'best crop' : question,
            last ?? guide.summary);
        if (_voiceView && guided != null && guided.endsWith(guide.help)) {
          guided =
              guided.substring(0, guided.length - guide.help.length).trim();
        }
      }
      if (_field != null && previous != guide?.index) {
        _conversation = guide?.current.brief == null
            ? null
            : FarmConversation(guide!.current.brief!);
      }
      if (widget.guide != null && previous != guide?.index) {
        _messages.removeRange(0, _messages.length - 1);
        _conversation = _brief == null ? null : FarmConversation(_brief!);
      }
      final requested = ReplyStyle.requested(q);
      if (requested != null) _style = requested;
      final guarded =
          (_brief ?? _field?.current.brief)?.fixedEstimateReply(question);
      final estimate = guided == null &&
          guarded == null &&
          _conversation != null &&
          (ReplyStyle.estimateQuestion(q) ||
              (_lastEstimate && ReplyStyle.restatesLast(q)));
      final direct = estimate && _style != ReplyStyle.auto
          ? _conversation!
              .explainEstimate(detailed: _style == ReplyStyle.detail)
          : guided ?? guarded ?? _conversation?.answer(question);
      _lastEstimate = estimate ||
          (previous != guide?.index && _brief != null) ||
          (direct != null &&
              direct.contains('₹') &&
              (direct.contains('left') ||
                  direct.contains('lose') ||
                  direct.contains('മിച്ചം') ||
                  direct.contains('നഷ്ടം')));
      if (direct != null) {
        answer = direct;
      } else if (_offline) {
        answer = _conversation?.clarify(offline: true) ??
            (widget.plotDialogue != null
                ? L10n.get(
                    'I can’t answer that offline. Would you like to check your field, profit, rain or buyer offers?',
                    'ഓഫ്‌ലൈനിൽ അതിനു മറുപടി പറയാനാകില്ല. കൃഷി, ലാഭം, മഴ, വാങ്ങുന്നവരുടെ വില എന്നിവയിൽ ഏത് നോക്കണം?')
                : L10n.get(
                    'Choose a saved plot for offline advice. I can also compare two buyer offers.',
                    'ഓഫ്‌ലൈനിൽ സഹായത്തിന് സ്ഥലം തിരഞ്ഞെടുക്കൂ. രണ്ടു വാങ്ങുന്നവരുടെ വിലയും താരതമ്യം ചെയ്യാം.'));
      } else {
        final place = widget.voiceLocation ?? AppState.advisoryLocation;
        final hasFix = place.latitude != 0 && place.longitude != 0;
        final response = await _client
            .post(Uri.parse('${ApiConfig.baseUrl}/api/v1/advisory/chat'),
                headers: {'Content-Type': 'application/json'},
                body: jsonEncode({
                  'question': question,
                  'reply_style': _style.name,
                  if ((_brief ?? _field?.current.brief)?.scenario != null)
                    'farm_conversation': true,
                  if (_voiceView) 'voice_mode': true,
                  'language': AppState.language,
                  'district': place.district,
                  'state': place.state,
                  if (hasFix) 'latitude': place.latitude,
                  if (hasFix) 'longitude': place.longitude,
                  if (widget.plantedCrop != null &&
                      widget.plantedCrop!.length <= 120)
                    'planted_crop': widget.plantedCrop,
                  'history': [
                    for (final m in recent)
                      {
                        'role': m['isUser'] == true ? 'user' : 'assistant',
                        'text': String.fromCharCodes(
                            (m['text'] as String).runes.take(4000))
                      }
                  ]
                }))
            .timeout(const Duration(seconds: 30));
        if (!mounted || generation != _generation) return;
        if (response.statusCode != 200) throw StateError('chat unavailable');
        final body = jsonDecode(utf8.decode(response.bodyBytes));
        final intent = FarmIntent.values
            .where((v) => v.name == body['farm_intent'])
            .firstOrNull;
        final local = intent == null ? null : _conversation?.respondTo(intent);
        final raw = body['answer'];
        if (body['farm_intent'] == 'clarify' && _conversation != null) {
          answer = _conversation!.clarify();
        } else if (local != null) {
          answer = local;
        } else if (usableChatReply(raw, question)) {
          answer = (raw as String).trim();
        } else if (_conversation != null) {
          answer = _conversation!.clarify();
        } else {
          answer = L10n.get(
              'Could you tell me the crop and what happened? You can also tap Weather or Market.',
              'ഏത് വിളയാണ്? എന്താണ് സംഭവിച്ചത്? കാലാവസ്ഥയോ വിപണിയോ തിരഞ്ഞെടുക്കാം.');
        }
      }
    } catch (_) {
      failed = true;
      answer = _conversation?.clarify(offline: true) ??
          L10n.get(
              'I couldn’t connect. Your question is still here. Tap retry when you’re ready.',
              'ബന്ധപ്പെടാനായില്ല. ചോദ്യം ഇവിടെ തന്നെയുണ്ട്. വീണ്ടും ശ്രമിക്കൂ.');
    }
    if (!mounted || generation != _generation) return;
    setState(() {
      if (failed) _messages.last['failed'] = true;
      _messages.add({
        'isUser': false,
        'text': answer,
        if (localOnly) 'localOnly': true,
        'failed': failed,
        if (failed) 'retry': question
      });
      _isLoading = false;
    });
    _scrollToBottom();
    if (_voiceView && !_speak && _handsFree) {
      setState(() => _handsFree = false);
    }
    if (failed && _voiceView) {
      if (_speak) await _readAndListen(answer, generation);
      return;
    }
    if (failed && _handsFree && _conversation == null) _endVoice();
    if (_speak && (!failed || _conversation != null)) {
      await _readAndListen(answer, generation);
    }
  }

  Future<void> _readAndListen(String answer, int generation) async {
    final brief = _brief;
    final spoken = brief == null
        ? answer
        : answer
            .replaceAll(RegExp(r',(?=[0-9])'), '')
            .replaceAllMapped(RegExp(r'₹([0-9]+(?:[.][0-9]+)?)'), (m) {
            final number = m[1]!.replaceFirst(RegExp(r'[.]00$'), '');
            return brief.ml ? '$number രൂപ' : '$number rupees';
          });
    if (!mounted ||
        generation != _generation ||
        !_speak ||
        ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    _playing = spoken;
    if (_interruptible && _handsFree) {
      await startListening(duringReply: true);
      if (!mounted ||
          generation != _generation ||
          !_speak ||
          questionController.text.isNotEmpty) {
        return;
      }
    }
    setState(() => _talking = true);
    await TTSService.speak(spoken,
        language: widget.plotDialogue != null &&
                Localizations.localeOf(context).languageCode == 'ml'
            ? 'ml'
            : AppState.language);
    if (TTSService.unavailableLocale.value != null && mounted) {
      setState(() => _notice = L10n.get(
          'Your phone does not have a voice installed for this language. You can still read the reply or install a voice in phone settings.',
          'ഈ ഭാഷയ്ക്കുള്ള ശബ്ദം ഫോണിൽ ലഭ്യമല്ല. മറുപടി വായിക്കാം അല്ലെങ്കിൽ ഫോൺ ക്രമീകരണങ്ങളിൽ ശബ്ദം ഇൻസ്റ്റാൾ ചെയ്യാം.'));
    }
    if (!mounted || generation != _generation) return;
    setState(() => _talking = false);
    if (isListening && questionController.text.isEmpty) {
      _turn?.close();
      _micSession++;
      setState(() => isListening = false);
      await speech.cancel();
    }
    if (mounted &&
        generation == _generation &&
        _handsFree &&
        !TTSService.isMuted &&
        ModalRoute.of(context)?.isCurrent == true &&
        questionController.text.isEmpty &&
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed) {
      await startListening();
    }
  }

  Future<void> _answerTap(bool yes) =>
      _quickQuestion(yes ? L10n.get('yes', 'വേണം') : L10n.get('no', 'വേണ്ട'));

  Future<void> _quickQuestion(String question) async {
    if (_isLoading || _cloudBusy || widget.plotDialogue == null) {
      return;
    }
    final generation = ++_generation;
    _micSession++;
    _turn?.close();
    final cancel = isListening;
    setState(() {
      isListening = false;
      _talking = false;
      _notice = null;
      _silences = 0;
      _speak = !TTSService.isMuted;
      questionController.clear();
    });
    await TTSService.stop();
    if (cancel) await speech.cancel();
    if (!mounted ||
        generation != _generation ||
        ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    await _sendQuestion(question);
  }

  Future<void> _resumeVoice({String? replay}) async {
    if (_isLoading) return;
    final generation = ++_generation;
    _micSession++;
    _turn?.close();
    final cancel = isListening;
    setState(() {
      _voiceView = true;
      _silences = 0;
      _notice = null;
      _handsFree = true;
      _speak = !TTSService.isMuted;
      isListening = false;
      _talking = false;
      questionController.clear();
    });
    if (cancel) await speech.cancel();
    await TTSService.stop();
    if (!mounted || generation != _generation || !_handsFree) return;
    if (replay != null && _speak) {
      await _readAndListen(replay, generation);
    } else {
      await startListening();
    }
  }

  Future<void> _budgetTap() async {
    var input = 'check profit';
    if (_enteringAmount) {
      String? unit;
      final value = await showDialog<String>(
        context: context,
        builder: (dialog) => StatefulBuilder(
            builder: (context, change) => AlertDialog(
                  scrollable: true,
                  title: Text(widget.plotDialogue?.extraPrompt ??
                      (widget.plotDialogue?.awaitingOffer == true
                          ? L10n.get('Buyer’s price per kilo (₹)',
                              'കിലോയ്ക്ക് കിട്ടുന്ന വില (₹)')
                          : _comparing
                              ? _offers.prompt
                              : _budget.prompt)),
                  content: Column(mainAxisSize: MainAxisSize.min, children: [
                    if (_offers.choosingUnit)
                      Wrap(spacing: 6, children: [
                        for (final choice in [
                          ('', L10n.get('Total', 'ആകെ')),
                          ('kg', L10n.get('Per kg', 'കിലോയ്ക്ക്')),
                          ('litre', L10n.get('Per litre', 'ലിറ്ററിന്')),
                          ('egg', L10n.get('Per egg', 'മുട്ടയ്ക്ക്'))
                        ])
                          ChoiceChip(
                              label: Text(choice.$2),
                              selected: unit == choice.$1,
                              onSelected: (_) =>
                                  change(() => unit = choice.$1)),
                      ]),
                    TextField(
                      autofocus: true,
                      keyboardType:
                          const TextInputType.numberWithOptions(decimal: true),
                      textInputAction: TextInputAction.done,
                      decoration: InputDecoration(
                          hintText: _offers.choosingUnit && unit == null
                              ? L10n.get('Choose a unit', 'അളവ് തിരഞ്ഞെടുക്കൂ')
                              : null),
                      enabled: !_offers.choosingUnit || unit != null,
                      onSubmitted: (s) => Navigator.pop(
                          dialog,
                          unit == null || unit!.isEmpty
                              ? s
                              : '${s.trim()} per $unit'),
                    )
                  ]),
                )),
      );
      if (!mounted ||
          !_enteringAmount ||
          value == null ||
          value.trim().isEmpty) {
        return;
      }
      input = value.trim();
    }
    setState(() {
      _notice = null;
      _speak = !TTSService.isMuted;
      _handsFree = false;
    });
    await _sendQuestion(input);
  }

  void _pauseVoice({bool keepQuestion = false}) {
    if (isListening) questionController.clear();
    _endVoice(keepQuestion: keepQuestion);
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollController.hasClients) {
        _scrollController.animateTo(
          _scrollController.position.maxScrollExtent,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Widget _chatBubble(Map<String, dynamic> msg) {
    final isUser = msg['isUser'] as bool;
    final bubble = Container(
      margin: const EdgeInsets.symmetric(vertical: 5),
      padding: const EdgeInsets.symmetric(horizontal: 15, vertical: 12),
      constraints: BoxConstraints(
        maxWidth: MediaQuery.of(context).size.width * (isUser ? 0.78 : 0.76),
      ),
      decoration: BoxDecoration(
        gradient: isUser
            ? const LinearGradient(
                colors: [Color(0xFF142A20), Color(0xFF1E5638)],
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
              )
            : null,
        color: isUser ? null : Colors.white,
        borderRadius: BorderRadius.only(
          topLeft: const Radius.circular(18),
          topRight: const Radius.circular(18),
          bottomLeft: Radius.circular(isUser ? 18 : 6),
          bottomRight: Radius.circular(isUser ? 6 : 18),
        ),
        border: isUser ? null : Border.all(color: const Color(0xFFD7E8DC)),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: isUser ? 0.10 : 0.04),
            blurRadius: 8,
            offset: const Offset(0, 3),
          ),
        ],
      ),
      child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(msg['text'] as String,
                style: TextStyle(
                    color: isUser ? Colors.white : const Color(0xFF15291E),
                    fontSize: 14.5,
                    height: 1.45)),
            if (msg['retry'] != null) ...[
              const SizedBox(height: 6),
              TextButton.icon(
                  style: TextButton.styleFrom(
                    padding:
                        const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    backgroundColor: const Color(0xFFE8F5E9),
                    foregroundColor: const Color(0xFF1B5E20),
                    minimumSize: Size.zero,
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                  ),
                  onPressed:
                      _isLoading ? null : () => _sendQuestion(msg['retry']),
                  icon: const Icon(Icons.refresh_rounded, size: 15),
                  label: const Text('Retry',
                      style: TextStyle(fontWeight: FontWeight.w700))),
            ],
          ]),
    );

    if (isUser) {
      return Align(alignment: Alignment.centerRight, child: bubble);
    }

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Container(
            width: 30,
            height: 30,
            margin: const EdgeInsets.only(right: 8, bottom: 6),
            decoration: BoxDecoration(
              color: const Color(0xFF12251D),
              borderRadius: BorderRadius.circular(10),
            ),
            child: const Icon(Icons.eco_rounded,
                size: 16, color: Color(0xFFFFC107)),
          ),
          Flexible(child: bubble),
        ],
      ),
    );
  }

  Widget _quickChip(String title, String question) {
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: ActionChip(
        elevation: 0,
        backgroundColor: Colors.white,
        side: const BorderSide(color: Color(0xFFCDE2D3)),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        avatar:
            const Icon(Icons.auto_awesome, size: 14, color: Color(0xFF1B5E20)),
        label: Text(title,
            style: const TextStyle(
                color: Color(0xFF12251D),
                fontSize: 12.5,
                fontWeight: FontWeight.w600)),
        onPressed: () async {
          _micSession++;
          if (isListening) await stopListening();
          if (!mounted || _isLoading) return;
          if (_speak) await TTSService.stop();
          if (mounted) _sendQuestion(question);
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    AppState.watchAll(ref);
    final farmDistrict =
        (widget.voiceLocation ?? AppState.activeFarm).district.trim();
    final planted = widget.plantedCrop?.trim();

    if (_voiceView) {
      final last = _messages.last['text'] as String;
      final phase = _talking
          ? VoicePhase.speaking
          : _isLoading
              ? VoicePhase.thinking
              : isListening
                  ? VoicePhase.listening
                  : _handsFree
                      ? VoicePhase.connecting
                      : VoicePhase.paused;
      return ValueListenableBuilder<TextEditingValue>(
          valueListenable: questionController,
          builder: (_, draft, child) => FarmVoice(
              answer: widget.plotDialogue?.awaitingAnswer == true &&
                      !_cloudBusy &&
                      !_isLoading
                  ? _answerTap
                  : null,
              quickQuestion: phase == VoicePhase.paused &&
                      !_cloudBusy &&
                      !_enteringAmount &&
                      widget.plotDialogue != null &&
                      !widget.plotDialogue!.awaitingAnswer
                  ? _quickQuestion
                  : null,
              offline: _offline,
              changeMode: _cloudBusy || _isLoading ? null : _changeMode,
              interruptible: _interruptible,
              live: () async {
                if (_interruptible) {
                  setState(() => _interruptible = false);
                  if (_talking && isListening) {
                    _turn?.close();
                    _micSession++;
                    setState(() => isListening = false);
                    await speech.cancel();
                  }
                  return;
                }
                questionController.clear();
                _endVoice(keepQuestion: true);
                final enable = await showDialog<bool>(
                    context: context,
                    builder: (ctx) => AlertDialog(
                            title: Text(L10n.get('Interrupt by voice?',
                                'ഇടയ്ക്ക് സംസാരിക്കണോ?')),
                            content: Text(L10n.get(
                                'The microphone will listen during replies. Use headphones to avoid echo. You can always tap to interrupt.',
                                'മറുപടി പറയുമ്പോഴും മൈക്ക് കേൾക്കും. പ്രതിധ്വനി ഒഴിവാക്കാൻ ഹെഡ്ഫോൺ ഉപയോഗിക്കൂ. തൊട്ടും ഇടയ്ക്ക് പറയാം.')),
                            actions: [
                              TextButton(
                                  onPressed: () => Navigator.pop(ctx, false),
                                  child: Text(L10n.get('Cancel', 'വേണ്ട'))),
                              FilledButton(
                                  onPressed: () => Navigator.pop(ctx, true),
                                  child: Text(L10n.get('Enable', 'തുടങ്ങാം'))),
                            ]));
                if (!mounted ||
                    !context.mounted ||
                    ModalRoute.of(context)?.isCurrent != true ||
                    WidgetsBinding.instance.lifecycleState !=
                        AppLifecycleState.resumed) {
                  return;
                }
                setState(() => _interruptible = enable == true);
                if (enable == true) await _resumeVoice();
              },
              ml: AppState.language == 'Malayalam' || AppState.language == 'ml',
              place: farmDistrict,
              phase: phase,
              online: !_offline &&
                      phase == VoicePhase.paused &&
                      !_enteringAmount &&
                      _notice != null &&
                      !_micUnavailable &&
                      !_cloudBusy
                  ? _repeatOnline
                  : null,
              caption: _notice ??
                  (draft.text.isNotEmpty
                      ? draft.text
                      : _messages.length == 1
                          ? L10n.get('What’s on your mind today?',
                              'ഇന്ന് എന്താണ് പറയാനുള്ളത്?')
                          : last),
              budget: phase == VoicePhase.paused &&
                      !_cloudBusy &&
                      !_isLoading &&
                      (_enteringAmount || widget.plotDialogue == null)
                  ? _budgetTap
                  : null,
              entering: _enteringAmount,
              tools: phase == VoicePhase.paused
                  ? () {
                      _pauseVoice();
                      if (widget.onTool != null) {
                        widget.onTool!(FarmTool.services);
                      } else {
                        Navigator.push(
                            context,
                            MaterialPageRoute(
                                builder: (_) => AllServicesScreen(
                                    planted: widget.plantedCrop,
                                    harvest: widget.onHarvest)));
                      }
                    }
                  : null,
              settings: _micUnavailable && _notice != null
                  ? () async {
                      try {
                        await Geolocator.openAppSettings();
                      } catch (_) {
                        if (mounted) {
                          setState(() => _notice = L10n.get(
                              'Open Settings, Apps, Agry-Key, Permissions, Microphone.',
                              'ഫോണിലെ ക്രമീകരണങ്ങളിൽ ആപ്പിന്റെ മൈക്ക് അനുമതി നോക്കൂ.'));
                        }
                      }
                    }
                  : null,
              retry: !_isLoading &&
                      !isListening &&
                      !_talking &&
                      _messages.last['retry'] is String
                  ? () {
                      setState(() {
                        _handsFree = true;
                        _speak = !TTSService.isMuted;
                        _notice = null;
                      });
                      _sendQuestion(_messages.last['retry'] as String);
                    }
                  : null,
              toggle: () {
                if (_cloudBusy) return;
                if (_talking) {
                  _resumeVoice();
                  return;
                }
                if (_isLoading) {
                  _generation++;
                  _messages.last['failed'] = true;
                  _isLoading = false;
                  _resumeVoice();
                  return;
                }
                if (isListening || phase == VoicePhase.connecting) {
                  _pauseVoice(keepQuestion: true);
                  return;
                }
                _resumeVoice();
              },
              replay: _isLoading || TTSService.isMuted || _messages.length == 1
                  ? null
                  : () => _resumeVoice(replay: last),
              chat: () {
                _pauseVoice(keepQuestion: true);
                setState(() => _voiceView = false);
                _scrollToBottom();
              },
              close: () {
                _pauseVoice();
                Navigator.maybePop(context);
              }));
    }
    return Scaffold(
      backgroundColor: const Color(0xFFF4F9F5),
      appBar: AppBar(
        backgroundColor: const Color(0xFF12251D),
        foregroundColor: Colors.white,
        elevation: 0,
        title: Row(
          children: [
            Container(
              width: 32,
              height: 32,
              decoration: BoxDecoration(
                color: const Color(0xFFFFC107),
                borderRadius: BorderRadius.circular(10),
              ),
              child: const Icon(Icons.eco_rounded,
                  size: 18, color: Color(0xFF12251D)),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    L10n.get(
                        'AI Assistant', 'AI സഹായി', 'AI सहायक', 'AI உதவியாளர்'),
                    style: const TextStyle(
                        color: Colors.white,
                        fontSize: 16.5,
                        fontWeight: FontWeight.w800),
                  ),
                  if (farmDistrict.isNotEmpty || (planted?.isNotEmpty ?? false))
                    Text(
                      [
                        if (farmDistrict.isNotEmpty) farmDistrict,
                        if (planted != null && planted.isNotEmpty) planted,
                      ].join(' · '),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                          color: Color(0xFFCCF5E5),
                          fontSize: 11.5,
                          fontWeight: FontWeight.w500),
                    ),
                ],
              ),
            ),
          ],
        ),
        actions: [
          IconButton(
              tooltip: L10n.get('Talk', 'സംസാരിക്കാം'),
              icon: const Icon(Icons.graphic_eq_rounded),
              onPressed: _isLoading
                  ? null
                  : () {
                      if (!isListening && questionController.text.isNotEmpty) {
                        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
                            content: Text(L10n.get(
                                'Send or clear your message first.',
                                'ആദ്യം സന്ദേശം അയയ്ക്കുകയോ മായ്ക്കുകയോ ചെയ്യൂ.'))));
                        return;
                      }
                      _resumeVoice();
                    }),
          IconButton(
              tooltip: 'Speak replies',
              icon: Icon(
                  _speak ? Icons.volume_up_rounded : Icons.volume_off_rounded,
                  color: Colors.white),
              onPressed: () {
                setState(() => _speak = !_speak);
                if (!_speak) {
                  _handsFree = false;
                  TTSService.stop();
                }
              }),
          IconButton(
              icon:
                  const Icon(Icons.delete_outline_rounded, color: Colors.white),
              tooltip: 'Clear chat',
              onPressed: () {
                _endVoice();
                questionController.clear();
                setState(() {
                  _generation++;
                  _isLoading = false;
                  _style = ReplyStyle.auto;
                  _lastEstimate = _brief != null;
                  _messages.clear();
                  final guide = widget.guide;
                  if (guide != null) {
                    _conversation =
                        _brief == null ? null : FarmConversation(_brief!);
                    _messages.add({
                      'isUser': false,
                      'text': '${guide.summary} ${guide.help}'
                    });
                    return;
                  }
                  final brief = _brief;
                  if (brief != null) {
                    _conversation = FarmConversation(brief);
                    _messages.add({'isUser': false, 'text': brief.intro});
                    return;
                  }
                  _welcome();
                });
              }),
        ],
      ),
      body: Column(
        children: [
          Container(
            margin: const EdgeInsets.fromLTRB(12, 10, 12, 6),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(16),
              border: Border.all(
                color: isListening
                    ? const Color(0xFF1B5E20)
                    : const Color(0xFFDCE9DF),
              ),
            ),
            child: Material(
              type: MaterialType.transparency,
              borderRadius: BorderRadius.circular(16),
              clipBehavior: Clip.antiAlias,
              child: SwitchListTile(
                dense: true,
                activeTrackColor: const Color(0xFF1B5E20),
                secondary: Container(
                  padding: const EdgeInsets.all(8),
                  decoration: BoxDecoration(
                    color: isListening
                        ? const Color(0xFFE8F5E9)
                        : const Color(0xFFF3F8F4),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Icon(
                    isListening
                        ? Icons.mic_rounded
                        : Icons.record_voice_over_outlined,
                    color: const Color(0xFF1B5E20),
                    size: 20,
                  ),
                ),
                title: Text(
                  isListening
                      ? L10n.get('Listening…', 'കേൾക്കുന്നു…')
                      : L10n.get('Hands-free conversation', 'സംസാരിക്കാം'),
                  style: const TextStyle(
                      fontWeight: FontWeight.w700,
                      fontSize: 13.5,
                      color: Color(0xFF12251D)),
                ),
                subtitle: Text(
                  L10n.get('Listen again after each spoken reply',
                      'ഓരോ മറുപടിക്കു ശേഷവും വീണ്ടും കേൾക്കും'),
                  style:
                      const TextStyle(fontSize: 11.5, color: Color(0xFF375244)),
                ),
                value: _handsFree,
                onChanged: (value) {
                  if (!value) {
                    _endVoice();
                    return;
                  }
                  if (TTSService.isMuted ||
                      _isLoading ||
                      questionController.text.isNotEmpty) {
                    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
                        content: Text(
                            'Unmute audio and finish the current message first.')));
                    return;
                  }
                  setState(() {
                    _handsFree = true;
                    _speak = true;
                  });
                  startListening();
                },
              ),
            ),
          ),
          if (_handsFree)
            FilterChip(
                selected: _interruptible,
                avatar: const Icon(Icons.headphones, size: 18),
                label: Text(L10n.get(
                    'Interrupt · headphones', 'ഇടയ്ക്ക് പറയാം · ഹെഡ്ഫോൺ')),
                onSelected: (enabled) {
                  setState(() => _interruptible = enabled);
                  if (enabled && _talking && !isListening) {
                    startListening(duringReply: true);
                  }
                  if (!enabled && isListening && _talking) stopListening();
                }),
          if (isListening)
            const SizedBox(height: 30, child: Center(child: MicMeter())),
          // Quick action chips
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  if (widget.guide case final guide?) ...[
                    _quickChip(guide.t('Repeat', 'വീണ്ടും'), 'repeat'),
                    if (guide.items.length > 1)
                      _quickChip(
                          guide.t('Next crop', 'അടുത്ത വിള'), 'next crop'),
                  ],
                  if (_brief != null)
                    for (final prompt in [
                      if (_brief!.scenario != null) ...[
                        _brief!.t('Extra costs', 'അധിക ചെലവ്'),
                        _brief!.t('My budget', 'ബജറ്റ്'),
                        _brief!.t('Break even', 'മുതൽ കിട്ടാൻ')
                      ],
                      ..._brief!.prompts,
                      if (_brief!.scenario != null)
                        _brief!.t('Reset', 'ആദ്യം മുതൽ')
                    ])
                      _quickChip(prompt, prompt)
                  else if (widget.guide == null) ...[
                    _quickChip(
                      L10n.get('Weather', 'കാലാവസ്ഥ', 'मौसम', 'வானிலை'),
                      L10n.get(
                        'Will it rain tomorrow in ${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'my region'}?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'എന്റെ പ്രദേശത്ത്'} നാളെ മഴ ഉണ്ടാകുമോ?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'मेरे क्षेत्र'} में कल बारिश होगी क्या?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'என் பகுதியில்'} நாளை மழை பெய்யுமா?',
                      ),
                    ),
                    _quickChip(
                      L10n.get('Market', 'വിപണി', 'बाज़ार', 'சந்தை'),
                      L10n.get(
                        'What is the current mandi price for paddy in ${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'my farm area'}?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'എന്റെ പ്രദേശത്ത്'} ഇന്നത്തെ നെല്ലിന്റെ വിപണി വില എത്രയാണ്?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'मेरे क्षेत्र'} में आज धान का मंडी भाव क्या है?',
                        '${AppState.activeFarm.district.isNotEmpty ? AppState.activeFarm.district : 'என் பகுதியில்'} இன்றைய நெல் சந்தை விலை என்ன?',
                      ),
                    ),
                    _quickChip(
                      L10n.get('Crop', 'വിള', 'फसल', 'பயிர்'),
                      L10n.get(
                        'What is the best crop to grow now in ${AppState.activeFarm.state.isNotEmpty ? AppState.activeFarm.state : 'my farm area'}?',
                        '${AppState.activeFarm.state.isNotEmpty ? AppState.activeFarm.state : 'എന്റെ പ്രദേശത്ത്'} ഇപ്പോൾ കൃഷി ചെയ്യാൻ പറ്റിയ വിള ഏതാണ്?',
                        '${AppState.activeFarm.state.isNotEmpty ? AppState.activeFarm.state : 'मेरे क्षेत्र'} में अभी उगाने के लिए सबसे अच्छी फसल कौन सी है?',
                        '${AppState.activeFarm.state.isNotEmpty ? AppState.activeFarm.state : 'என் பகுதியில்'} இப்போது பயிரிட சிறந்த பயிர் எது?',
                      ),
                    ),
                    _quickChip(
                      L10n.get('Soil', 'മണ്ണ്', 'मिट्टी', 'மண்'),
                      L10n.get(
                        'How do I improve soil health and reduce fertilizer costs?',
                        'മണ്ണിന്റെ ആരോഗ്യം എങ്ങനെ മെച്ചപ്പെടുത്താം, വളച്ചെലവ് കുറയ്ക്കാം?',
                        'मिट्टी की सेहत कैसे सुधारें और खाद का खर्च कैसे कम करें?',
                        'மண் வளத்தை மேம்படுத்தி உரச் செலவை குறைப்பது எப்படி?',
                      ),
                    ),
                    _quickChip(
                      L10n.get('Schemes', 'പദ്ധതി', 'योजना', 'திட்டம்'),
                      L10n.get(
                        'What government schemes am I eligible for as a farmer?',
                        'കർഷകന് ലഭിക്കാവുന്ന സർക്കാർ പദ്ധതികൾ ഏതൊക്കെയാണ്?',
                        'एक किसान के रूप में मैं किन सरकारी योजनाओं के लिए पात्र हूँ?',
                        'விவசாயியாக நான் தகுதியுள்ள அரசு திட்டங்கள் என்ன?',
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),

          // Chat messages
          Expanded(
            child: ListView.builder(
              controller: _scrollController,
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 12),
              itemCount: _messages.length + (_isLoading ? 1 : 0),
              itemBuilder: (context, index) {
                if (_isLoading && index == _messages.length) {
                  return Row(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Container(
                        width: 30,
                        height: 30,
                        margin: const EdgeInsets.only(right: 8, bottom: 6),
                        decoration: BoxDecoration(
                          color: const Color(0xFF12251D),
                          borderRadius: BorderRadius.circular(10),
                        ),
                        child: const Icon(Icons.eco_rounded,
                            size: 16, color: Color(0xFFFFC107)),
                      ),
                      Container(
                        margin: const EdgeInsets.symmetric(vertical: 6),
                        padding: const EdgeInsets.symmetric(
                            horizontal: 14, vertical: 12),
                        decoration: BoxDecoration(
                          color: Colors.white,
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: const Color(0xFFD7E8DC)),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const SizedBox(
                              width: 16,
                              height: 16,
                              child: CircularProgressIndicator(
                                strokeWidth: 2,
                                color: Color(0xFF1B5E20),
                              ),
                            ),
                            const SizedBox(width: 10),
                            Text(
                              L10n.get('Thinking...', 'ചിന്തിക്കുന്നു...',
                                  'सोच रहा है...', 'யோசிக்கிறது...'),
                              style: TextStyle(
                                  color: Colors.grey.shade700, fontSize: 13.5),
                            ),
                          ],
                        ),
                      ),
                    ],
                  );
                }
                return _chatBubble(_messages[index]);
              },
            ),
          ),

          // Input area
          Container(
            padding: const EdgeInsets.fromLTRB(12, 10, 12, 12),
            decoration: BoxDecoration(
              color: Colors.white,
              border: const Border(top: BorderSide(color: Color(0xFFE0EDE4))),
              boxShadow: [
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.04),
                  blurRadius: 10,
                  offset: const Offset(0, -3),
                ),
              ],
            ),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    readOnly: isListening,
                    controller: questionController,
                    maxLines: 2,
                    minLines: 1,
                    style: const TextStyle(
                        color: Color(0xFF15291E), fontSize: 14.5),
                    textInputAction: TextInputAction.send,
                    onSubmitted: _sendQuestion,
                    decoration: InputDecoration(
                      hintText: L10n.get(
                        'Ask your farming question...',
                        'നിങ്ങളുടെ ചോദ്യം ചോദിക്കൂ...',
                        'अपना सवाल पूछें...',
                        'உங்கள் கேள்வி கேளுங்கள்...',
                      ),
                      hintStyle: const TextStyle(
                          color: Color(0xFF52665A), fontSize: 14),
                      prefixIcon: const Icon(Icons.chat_bubble_outline_rounded,
                          color: Color(0xFF1B5E20), size: 20),
                      filled: true,
                      fillColor: const Color(0xFFF5FAF6),
                      contentPadding: const EdgeInsets.symmetric(
                          horizontal: 16, vertical: 10),
                      border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(24),
                        borderSide: const BorderSide(color: Color(0xFFD2E4D7)),
                      ),
                      enabledBorder: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(24),
                        borderSide: const BorderSide(color: Color(0xFFD2E4D7)),
                      ),
                      focusedBorder: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(24),
                        borderSide: const BorderSide(
                            color: Color(0xFF1B5E20), width: 1.8),
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                CircleAvatar(
                  backgroundColor:
                      isListening ? Colors.red : const Color(0xFFE8F5E9),
                  child: IconButton(
                    icon: Icon(
                      isListening ? Icons.mic_off : Icons.mic_rounded,
                      color:
                          isListening ? Colors.white : const Color(0xFF1B5E20),
                    ),
                    onPressed: () async {
                      if (isListening) {
                        _endVoice(keepQuestion: true);
                      } else {
                        if (_isLoading) {
                          _generation++;
                          setState(() {
                            _isLoading = false;
                            _messages.last['failed'] = true;
                          });
                        }
                        _talking = false;
                        await startListening();
                      }
                    },
                  ),
                ),
                const SizedBox(width: 6),
                CircleAvatar(
                  backgroundColor: const Color(0xFF12251D),
                  child: IconButton(
                    icon: const Icon(Icons.send, color: Colors.white),
                    onPressed: _isLoading
                        ? null
                        : () => _sendQuestion(questionController.text),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
