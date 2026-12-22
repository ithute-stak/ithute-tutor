import 'dart:convert';

import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:http/http.dart' as http;

typedef Json = Map<String, dynamic>;
List<Json> rows(dynamic value) => (value as List? ?? []).cast<Json>();

class SchoolClient {
  SchoolClient(this.client);
  final http.Client client;

  Future<dynamic> request(String path, {String? school, Json? body}) async {
    final uri = Uri.base.resolve('/api/$path');
    final headers = {
      if (school != null) 'X-School-ID': school,
      if (body != null) 'Content-Type': 'application/json',
    };
    final response = await (body == null
            ? client.get(uri, headers: headers)
            : client.post(uri, headers: headers, body: jsonEncode(body)))
        .timeout(const Duration(seconds: 15));
    if (response.statusCode == 401) throw const SignedOut();
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw const FormatException('School request failed');
    }
    return jsonDecode(utf8.decode(response.bodyBytes));
  }
}

class SignedOut implements Exception {
  const SignedOut();
}

sealed class SchoolEvent {}
class OpenSchool extends SchoolEvent {
  OpenSchool([this.id, this.calendar = false]);
  final bool calendar;
  final String? id;
}
class LeaveSchool extends SchoolEvent {}
class SubmitWork extends SchoolEvent {
  SubmitWork(this.id, this.answer);
  final String id;
  final String answer;
}

class SchoolState {
  const SchoolState({this.schools = const [], this.id, this.portal,
    this.loading = false, this.signedOut = false, this.message});
  final List<Json> schools;
  final String? id;
  final Json? portal;
  final bool loading;
  final bool signedOut;
  final String? message;
}

class SchoolBloc extends Bloc<SchoolEvent, SchoolState> {
  SchoolBloc(this.api) : super(const SchoolState()) {
    on<SchoolEvent>(_handle);
  }
  final SchoolClient api;
  bool _busy = false;

  Future<void> _handle(SchoolEvent event, Emitter<SchoolState> emit) async {
    if (_busy) return;
    _busy = true;
    final previous = state;
    var sent = false;
    emit(const SchoolState(loading: true));
    try {
      if (event is LeaveSchool) {
        await api.request('auth/logout', body: {});
        emit(const SchoolState(signedOut: true));
        return;
      }
      if (event is SubmitWork && previous.id != null) {
        await api.request('lms/assignments/${event.id}/submissions',
            school: previous.id, body: {'answer_text': event.answer.trim()});
        sent = true;
      }
      final schools = rows(await api.request('schools/mine'));
      final requested = event is OpenSchool ? event.id : previous.id;
      final id = schools.any((s) => s['school_id'] == requested)
          ? requested : schools.length == 1 ? schools.first['school_id'] as String : null;
      if (id == null) {
        emit(SchoolState(schools: schools, message: schools.isEmpty
            ? 'No active school membership.' : 'Choose a school.'));
        return;
      }
      if (event is OpenSchool && previous.id != id) {
        await api.request('schools/$id/activate', body: {});
      }
      final portal = await api.request('portal/me', school: id) as Json;
      if (event is OpenSchool && event.calendar) {
        try {
          final data = await Future.wait([
            api.request('academic/years', school: id),
            api.request('academic/terms', school: id),
          ]);
          portal['years'] = rows(data.first);
          portal['terms'] = rows(data.last).toList()
            ..sort((a, b) => (a['start_date'] as String).compareTo(b['start_date']));
        } on SignedOut {
          rethrow;
        } catch (_) {
          portal['calendarError'] = true;
        }
      }
      emit(SchoolState(schools: schools, id: id, portal: portal,
          message: sent ? 'Work submitted.' : null));
    } on SignedOut {
      emit(const SchoolState(signedOut: true));
    } catch (_) {
      emit(SchoolState(schools: previous.schools, message: sent
          ? 'Work submitted. Refresh to see your status.'
          : event is SubmitWork ? 'Check your submission history before retrying.'
          : event is LeaveSchool ? 'Sign out failed. Retry before leaving this device.'
          : 'Unable to open school. Check your connection and retry.'));
    } finally {
      _busy = false;
    }
  }

  @override
  Future<void> close() {
    api.client.close();
    return super.close();
  }
}
