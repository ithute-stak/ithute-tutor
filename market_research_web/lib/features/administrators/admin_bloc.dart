import 'dart:convert';

import 'package:flutter_bloc/flutter_bloc.dart';
import '../../research_bloc.dart';

class AccessEntry {
  AccessEntry.fromJson(Map<String, dynamic> data)
      : suspended = data['suspended'] == true,
        actor = data['changed_by'] as String,
        time = DateTime.parse(data['changed_at'] as String).toLocal();

  final bool suspended;
  final String actor;
  final DateTime time;
}

class AdminAccount {
  AdminAccount.fromJson(Map<String, dynamic> data)
      : email = data['email'] as String,
        manager = data['can_manage_admins'] == true,
        pending = data['must_change_password'] == true,
        suspended = data['suspended'] == true,
        revision = data['access_revision'] as int? ?? 0,
        history = List.unmodifiable((data['history'] as List? ?? const [])
            .cast<Map<String, dynamic>>()
            .map(AccessEntry.fromJson));

  final String email;
  final bool manager, pending, suspended;
  final int revision;
  final List<AccessEntry> history;
  String get action => suspended ? 'Reactivate' : 'Suspend';
  String get status => suspended ? 'Suspended' : pending ? 'Password change required' : 'Active';
}

sealed class AdminEvent {
  const AdminEvent();
}

class AdminListRequested extends AdminEvent {
  const AdminListRequested();
}

class AdminFormToggled extends AdminEvent {
  const AdminFormToggled();
}

class PasswordVisibilityToggled extends AdminEvent {
  const PasswordVisibilityToggled();
}

class AdminSubmitted extends AdminEvent {
  const AdminSubmitted(this.email, this._password);
  final String email, _password;
}

class AccessPrompted extends AdminEvent {
  const AccessPrompted(this.account);
  final AdminAccount? account;
}

class AccessConfirmed extends AdminEvent {
  const AccessConfirmed(this.account);
  final AdminAccount account;
}

class HistoryToggled extends AdminEvent {
  const HistoryToggled(this.email);
  final String email;
}

class AdminState {
  const AdminState({
    this.accounts = const [],
    this.busy = false,
    this.editing = false,
    this.revealed = false,
    this.created,
    this.notice,
    this.confirming,
    this.historyFor,
    this.error,
  });

  final List<AdminAccount> accounts;
  final bool busy, editing, revealed;
  final String? created, notice, error, historyFor;
  final AdminAccount? confirming;
}

class AdminBloc extends Bloc<AdminEvent, AdminState> {
  AdminBloc(this.repo) : super(const AdminState()) {
    on<AdminListRequested>(_load);
    on<AdminSubmitted>(_submit);
    on<AccessConfirmed>(_access);
    on<AccessPrompted>((event, emit) {
      final account = event.account;
      if (state.busy || state.editing) return;
      if (account != null && (account.manager || !state.accounts.contains(account))) return;
      emit(AdminState(accounts: state.accounts, confirming: account));
    });
    on<HistoryToggled>((event, emit) {
      if (state.busy || state.editing) return;
      emit(AdminState(
        accounts: state.accounts,
        historyFor: state.historyFor == event.email ? null : event.email,
      ));
    });
    on<AdminFormToggled>((_, emit) {
      if (state.busy) return;
      emit(AdminState(accounts: state.accounts, editing: !state.editing));
    });
    on<PasswordVisibilityToggled>((_, emit) {
      if (state.busy || !state.editing) return;
      emit(AdminState(
        accounts: state.accounts,
        editing: true,
        revealed: !state.revealed,
        error: state.error,
      ));
    });
  }

  final ResearchRepository repo;
  static const path = 'admin/accounts';

  Future<void> _load(AdminListRequested event, Emitter<AdminState> emit) async {
    if (state.busy) return;
    emit(AdminState(accounts: state.accounts, busy: true, editing: state.editing));
    try {
      final data = await repo.get(path);
      final accounts = (data['items'] as List).cast<Map<String, dynamic>>();
      emit(AdminState(
        accounts: List.unmodifiable(accounts.map(AdminAccount.fromJson)),
        editing: state.editing,
      ));
    } catch (e) {
      _failure(e, emit);
    }
  }

  Future<void> _submit(AdminSubmitted event, Emitter<AdminState> emit) async {
    if (state.busy || !state.editing) return;
    emit(AdminState(accounts: state.accounts, editing: true, busy: true));
    try {
      final response = await repo.client.post(
        repo.endpoint(path),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'email': event.email.trim(), 'temporary_password': event._password}),
      ).timeout(const Duration(seconds: 20));
      if (response.statusCode != 201) throw ResearchFailure(response.statusCode);
      final added = AdminAccount.fromJson(jsonDecode(utf8.decode(response.bodyBytes)));
      emit(AdminState(accounts: List.unmodifiable([...state.accounts, added]), created: added.email));
    } catch (e) {
      _failure(e, emit);
    }
  }

  Future<void> _access(AccessConfirmed event, Emitter<AdminState> emit) async {
    final target = event.account;
    if (state.busy || target.manager || state.confirming != target) return;
    emit(AdminState(accounts: state.accounts, busy: true));
    try {
      final response = await repo.client.post(
        repo.endpoint('$path/access'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({
          'email': target.email,
          'action': target.action.toLowerCase(),
          'revision': target.revision,
        }),
      ).timeout(const Duration(seconds: 20));
      if (response.statusCode != 200) throw ResearchFailure(response.statusCode);
      final updated = AdminAccount.fromJson(jsonDecode(utf8.decode(response.bodyBytes)));
      if (updated.email != target.email || updated.suspended == target.suspended) {
        throw const FormatException('Unexpected account state');
      }
      final message = updated.suspended
          ? 'Access suspended for ${updated.email}. All Tutor dashboard sessions ended.'
          : 'Access restored for ${updated.email}. They can sign in again.';
      emit(AdminState(
        accounts: List.unmodifiable(state.accounts.map((a) => a == target ? updated : a)),
        notice: message,
      ));
    } catch (e) {
      _failure(e, emit, access: true);
    }
  }

  void _failure(Object e, Emitter<AdminState> emit, {bool access = false}) {
    final status = e is ResearchFailure ? e.status : null;
    if (status == 401 || status == 403) {
      emit(const AdminState(error: 'Sign in with an account that can manage administrators.'));
      return;
    }
    emit(AdminState(
      accounts: state.accounts,
      editing: state.editing,
      error: switch (status) {
        404 || 409 when access => 'This account changed. Refresh the list before trying again.',
        422 when access => 'Could not change access. Refresh the staff list.',
        409 => 'An administrator already uses this email address.',
        422 => 'Check the email address and temporary password.',
        _ => 'Could not confirm the result. Refresh the list before trying again.',
      },
    ));
  }
}
