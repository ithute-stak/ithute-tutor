import 'dart:convert';
import 'package:flutter_bloc/flutter_bloc.dart';
import '../../research_bloc.dart';

typedef Json = Map<String, dynamic>;

enum ApplicationStatus {
  submitted('submitted', 'New', ''),
  review('under_review', 'In review', 'Start review'),
  accepted('accepted', 'Accepted', 'Accept'),
  waiting('waitlisted', 'Waitlisted', 'Waitlist'),
  rejected('rejected', 'Rejected', 'Reject'),
  withdrawn('withdrawn', 'Withdrawn', 'Withdraw');

  const ApplicationStatus(this.code, this.label, this.action);
  final String code, label, action;
  static ApplicationStatus parse(String code) => values.firstWhere((s) => s.code == code);
}

class IntakePlaces {
  IntakePlaces(Json json) : capacity = json['capacity'], accepted = json['accepted'];

  final int? capacity;
  final int accepted;
  bool get available => capacity != null && accepted < capacity!;
  String get description =>
      capacity == null ? 'Capacity not set' : '$accepted of $capacity places filled';
}

class ApplicationSummary {
  ApplicationSummary(Json json)
    : id = json['id'],
      name = "${json['first_name']} ${json['last_name']}",
      course = json['course'],
      intake = json['intake'],
      submitted = DateTime.parse(json['created_at']),
      status = ApplicationStatus.parse(json['status']);
  final String id, name, course, intake;
  final DateTime submitted;
  final ApplicationStatus status;
}

class ReviewDetails extends ApplicationSummary {
  ReviewDetails(Json json)
    : revision = json['revision'],
      phone = json['phone'],
      places = IntakePlaces(json),
      fee = double.tryParse(json['tuition_maloti'].toString()),
      consent = json['consent'] == true && json['adult'] == true,
      consentVersion = json['consent_version'],
      actions = (json['actions'] as List).cast<String>().map(ApplicationStatus.parse).toList(),
      history = (json['history'] as List).cast<Json>(),
      super(json);
  final int revision;
  final String phone, consentVersion;
  final IntakePlaces places;
  final double? fee;
  final bool consent;
  final List<ApplicationStatus> actions;
  final List<Json> history;
}

const pageSize = 20;

class QueuePage {
  QueuePage(Json json)
    : items = (json['items'] as List).cast<Json>().map(ApplicationSummary.new).toList(),
      counts = Map<String, int>.from(json['counts']),
      intakes = (json['intakes'] as List).cast<Json>(),
      offset = json['offset'],
      total = json['total'];
  final List<ApplicationSummary> items;
  final Map<String, int> counts;
  final List<Json> intakes;
  final int offset, total;
  int get all => counts.values.fold(0, (n, value) => n + value);
}

class ApplicationApi {
  const ApplicationApi(this.repo);
  final ResearchRepository repo;
  static const path = 'registration/admin/applications';

  Future<QueuePage> list(
    String term,
    String intake,
    ApplicationStatus? status,
    int offset,
  ) async {
    final query = Uri(
      queryParameters: {
        if (term.isNotEmpty) 'q': term,
        if (intake.isNotEmpty) 'intake_id': intake,
        if (status != null) 'status': status.code,
        'offset': offset.toString(),
        'limit': pageSize.toString(),
      },
    ).query;
    return QueuePage(await repo.get('$path?$query'));
  }

  Future<ReviewDetails> details(String id) async => ReviewDetails(await repo.get('$path/$id'));

  Future<void> decide(ReviewDetails item, ApplicationStatus action, String note) async {
    final res = await repo.client
        .post(
          repo.endpoint('$path/${item.id}/decision'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({
            'revision': item.revision,
            'status': action.code,
            'note': note.trim(),
          }),
        )
        .timeout(const Duration(seconds: 20));
    if (res.statusCode == 409) {
      throw DecisionConflict((jsonDecode(res.body) as Json)['detail'] as String);
    }
    if (res.statusCode != 200) throw ResearchFailure(res.statusCode);
  }
}

class DecisionConflict implements Exception {
  const DecisionConflict(this.message);
  final String message;
}

String reviewError(Object error) {
  if (error is DecisionConflict) return error.message;
  if (error is ResearchFailure && (error.status == 401 || error.status == 403)) {
    return 'Access unavailable. Sign in as an administrator to continue.';
  }
  return 'Could not confirm the latest application data. Refresh before trying again.';
}

class QueueState {
  const QueueState({this.page, this.loading = false, this.error});
  final QueuePage? page;
  final bool loading;
  final String? error;
}

/// A queue belongs to one open dashboard section. Leaving it drops applicant data.
class ApplicationsCubit extends Cubit<QueueState> {
  ApplicationsCubit(this.api) : super(const QueueState());
  final ApplicationApi api;
  String term = '', intake = '';
  ApplicationStatus? status;
  int _request = 0;

  Future<void> filter({String? search, String? intakeId}) {
    term = search?.trim() ?? term;
    intake = intakeId ?? intake;
    return load(0);
  }

  Future<void> select(ApplicationStatus? value) {
    status = value;
    return load(0);
  }

  Future<void> clear() {
    term = intake = '';
    return select(null);
  }

  Future<void> load([int? offset]) async {
    final request = ++_request;
    final previous = state.page;
    emit(QueueState(page: previous, loading: true));
    try {
      final page = await api.list(term, intake, status, offset ?? previous?.offset ?? 0);
      if (!isClosed && request == _request) emit(QueueState(page: page));
    } catch (error) {
      if (!isClosed && request == _request) emit(QueueState(error: reviewError(error)));
    }
  }
}
