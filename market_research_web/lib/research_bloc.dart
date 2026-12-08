import 'dart:convert';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:http/http.dart' as http;

class ResearchRepository {
  ResearchRepository({http.Client? client}) : client = client ?? http.Client();
  final http.Client client;
  Uri endpoint(String path) => Uri.base.resolve('/api/market-research/$path');
  Future<Map<String, dynamic>> get(String path) async {
    final r = await client
        .get(endpoint(path))
        .timeout(const Duration(seconds: 15));
    if (r.statusCode != 200) throw ResearchFailure(r.statusCode);
    return Map<String, dynamic>.from(jsonDecode(r.body) as Map);
  }

  Future<String> submit(Map<String, dynamic> payload) async {
    final r = await client
        .post(
          endpoint('responses'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode(payload),
        )
        .timeout(const Duration(seconds: 20));
    if (r.statusCode != 201) throw ResearchFailure(r.statusCode);
    return (jsonDecode(r.body) as Map)['reference'] as String;
  }

  Future<void> registerContact(Map<String, dynamic> payload) async {
    final r = await client.post(endpoint('contacts'), headers: {'Content-Type': 'application/json'}, body: jsonEncode(payload)).timeout(const Duration(seconds: 20));
    if (r.statusCode != 201) throw ResearchFailure(r.statusCode);
  }

  Future<void> saveSite(Map<String, dynamic> payload) async {
    final r = await client.post(endpoint('sites'), headers: {'Content-Type': 'application/json'}, body: jsonEncode(payload)).timeout(const Duration(seconds: 20));
    if (r.statusCode != 201) throw ResearchFailure(r.statusCode);
  }

  void close() => client.close();
}

class ResearchFailure implements Exception {
  const ResearchFailure(this.status);
  final int status;
}

enum ResearchStatus { initial, loading, ready, submitting, success, failure }

class ResearchState {
  const ResearchState({
    this.status = ResearchStatus.initial,
    this.options = const {},
    this.answers = const {},
    this.courses = const {},
    this.consent = false,
    this.step = 0,
    this.error,
    this.reference,
  });
  final ResearchStatus status;
  final Map<String, dynamic> options;
  final Map<String, String> answers;
  final Set<String> courses;
  final bool consent;
  final int step;
  final String? error, reference;
  bool get busy =>
      status == ResearchStatus.loading || status == ResearchStatus.submitting;
  ResearchState copy({
    ResearchStatus? status,
    Map<String, dynamic>? options,
    Map<String, String>? answers,
    Set<String>? courses,
    bool? consent,
    int? step,
    String? error,
    String? reference,
  }) => ResearchState(
    status: status ?? this.status,
    options: options ?? this.options,
    answers: answers ?? this.answers,
    courses: courses ?? this.courses,
    consent: consent ?? this.consent,
    step: step ?? this.step,
    error: error,
    reference: reference ?? this.reference,
  );
  bool validStep(int index) {
    bool has(String key) => (answers[key] ?? '').trim().isNotEmpty;
    return switch (index) {
      0 =>
        has('district') &&
            (answers['town'] ?? '').trim().length >= 2 &&
            (answers['town'] ?? '').trim().length <= 100 &&
            has('mode') &&
            (answers['mode'] == 'online' || has('campus')),
      1 => courses.isNotEmpty,
      2 =>
        ['budget', 'schedule', 'device', 'internet', 'readiness'].every(has) &&
            consent,
      _ => false,
    };
  }
}

sealed class ResearchEvent {
  const ResearchEvent();
}

class SurveyStarted extends ResearchEvent {
  const SurveyStarted();
}

class AnswerChanged extends ResearchEvent {
  const AnswerChanged(this.key, this.value);
  final String key, value;
}

class CourseToggled extends ResearchEvent {
  const CourseToggled(this.course);
  final String course;
}

class ConsentChanged extends ResearchEvent {
  const ConsentChanged(this.value);
  final bool value;
}

class StepChanged extends ResearchEvent {
  const StepChanged(this.step);
  final int step;
}

class SurveySubmitted extends ResearchEvent {
  const SurveySubmitted();
}

class SurveyReset extends ResearchEvent {
  const SurveyReset();
}

class ResearchBloc extends Bloc<ResearchEvent, ResearchState> {
  ResearchBloc(this.repository) : super(const ResearchState()) {
    on<SurveyStarted>((event, emit) async {
      if (state.busy || state.options.isNotEmpty) return;
      emit(state.copy(status: ResearchStatus.loading));
      try {
        final data = await repository.get('options');
        emit(
          state.copy(
            status: ResearchStatus.ready,
            options: Map.unmodifiable(data),
          ),
        );
      } catch (_) {
        emit(
          state.copy(
            status: ResearchStatus.failure,
            error: 'We could not load the survey. Please retry.',
          ),
        );
      }
    });
    on<AnswerChanged>((event, emit) {
      if (state.busy || state.status == ResearchStatus.success) return;
      final values = {...state.answers, event.key: event.value};
      if (event.key == 'mode' && event.value != state.answers['mode'])
        values.remove('campus');
      emit(state.copy(answers: Map.unmodifiable(values)));
    });
    on<CourseToggled>((event, emit) {
      if (state.busy || state.status == ResearchStatus.success) return;
      final values = {...state.courses};
      if (!values.add(event.course)) values.remove(event.course);
      emit(state.copy(courses: Set.unmodifiable(values)));
    });
    on<ConsentChanged>((event, emit) {
      if (!state.busy && state.status != ResearchStatus.success)
        emit(state.copy(consent: event.value));
    });
    on<StepChanged>((event, emit) {
      if (state.busy ||
          state.status == ResearchStatus.success ||
          event.step < 0 ||
          event.step > 2 ||
          event.step > state.step + 1)
        return;
      if (event.step > state.step && !state.validStep(state.step)) {
        emit(state.copy(error: 'Complete this step before continuing.'));
        return;
      }
      emit(state.copy(step: event.step));
    });
    on<SurveySubmitted>((event, emit) async {
      if (state.busy || state.status == ResearchStatus.success) return;
      for (var i = 0; i < 3; i++) {
        if (!state.validStep(i)) {
          emit(
            state.copy(
              step: i,
              error: 'Please complete the required questions.',
            ),
          );
          return;
        }
      }
      final payload = <String, dynamic>{
        ...state.answers,
        'town': state.answers['town']!.trim(),
        'courses': state.courses.toList(),
        'consent': state.consent,
        if (state.answers['mode'] == 'online') 'campus': 'Not applicable',
      };
      emit(state.copy(status: ResearchStatus.submitting));
      try {
        final reference = await repository.submit(payload);
        emit(state.copy(status: ResearchStatus.success, reference: reference));
      } on ResearchFailure catch (e) {
        emit(
          state.copy(
            status: ResearchStatus.failure,
            error: e.status == 429
                ? 'Too many attempts. Please try later.'
                : 'We could not confirm your submission. Please try again.',
          ),
        );
      } catch (_) {
        emit(
          state.copy(
            status: ResearchStatus.failure,
            error: 'Connection interrupted. Your answers are still here.',
          ),
        );
      }
    });
    on<SurveyReset>((event, emit) {
      if (!state.busy)
        emit(
          ResearchState(status: ResearchStatus.ready, options: state.options),
        );
    });
  }
  final ResearchRepository repository;
}

class DashboardState {
  const DashboardState({this.loading = false, this.summary, this.error});
  final bool loading;
  final Map<String, dynamic>? summary;
  final String? error;
}

class DashboardCubit extends Cubit<DashboardState> {
  DashboardCubit(this.repository) : super(const DashboardState());
  final ResearchRepository repository;
  Map<String, String> filters = {};
  String get filterQuery => filters.isEmpty ? '' : '?${Uri(queryParameters: filters).query}';
  Future<void> refresh({Map<String, String>? scope}) async {
    if (state.loading) return;
    if (scope != null) filters = Map.unmodifiable(scope);
    emit(const DashboardState(loading: true));
    try {
      final result = await repository.get('summary$filterQuery');
      if (!isClosed) emit(DashboardState(summary: result));
    } on ResearchFailure catch (e) {
      if (!isClosed)
        emit(
          DashboardState(
            error: e.status == 401 || e.status == 403
                ? 'Sign in to Tutor as a platform administrator, then retry.'
                : 'Dashboard unavailable. Retry shortly.',
          ),
        );
    } catch (_) {
      if (!isClosed)
        emit(
          const DashboardState(
            error: 'Dashboard unavailable. Check your connection.',
          ),
        );
    }
  }
}
