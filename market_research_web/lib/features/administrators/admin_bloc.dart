import 'dart:convert';

import 'package:flutter_bloc/flutter_bloc.dart';
import '../../research_bloc.dart';

class AdminAccount {
  AdminAccount.fromJson(Map<String, dynamic> data)
      : email = data['email'] as String,
        manager = data['can_manage_admins'] == true,
        pending = data['must_change_password'] == true;

  final String email;
  final bool manager, pending;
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

class AdminState {
  const AdminState({
    this.accounts = const [],
    this.busy = false,
    this.editing = false,
    this.revealed = false,
    this.created,
    this.error,
  });

  final List<AdminAccount> accounts;
  final bool busy, editing, revealed;
  final String? created, error;
}

class AdminBloc extends Bloc<AdminEvent, AdminState> {
  AdminBloc(this.repo) : super(const AdminState()) {
    on<AdminListRequested>(_load);
    on<AdminSubmitted>(_submit);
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

  void _failure(Object e, Emitter<AdminState> emit) {
    final status = e is ResearchFailure ? e.status : null;
    if (status == 401 || status == 403) {
      emit(const AdminState(error: 'Sign in with an account that can manage administrators.'));
      return;
    }
    emit(AdminState(
      accounts: state.accounts,
      editing: state.editing,
      error: switch (status) {
        409 => 'An administrator already uses this email address.',
        422 => 'Check the email address and temporary password.',
        _ => 'Could not confirm the result. Refresh the list before trying again.',
      },
    ));
  }
}
