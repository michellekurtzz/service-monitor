export type PublicUser = {
  id: number;
  name: string;
  email: string;
  created_at: string;
};

export type RegistrationInput = {
  name: string;
  email: string;
  password: string;
};

export type LoginInput = {
  email: string;
  password: string;
};

export type LoginResponse = {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: PublicUser;
};
